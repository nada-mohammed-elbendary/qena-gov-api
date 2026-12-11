"""app.py - FastAPI service + web UI.

Run (from this folder):
    uvicorn app:app --host 0.0.0.0 --port 8001

POST /ask   {"question": "...", "faculty": "..."(optional)}
        ->  {"status": "...", "answer": "...", "sources": [{"url": "...", "retrieved_at": "YYYY-MM-DD"}],
             "faculty": "..."(faculty the answer was about, if any),
             "answers": [...]  (only when the message held several questions: one entry per question)}
GET  /health                    liveness + data version
GET  /                          web UI
GET  /api/directory, /api/faculties

Configuration (environment variables, all optional)
    CORS_ORIGINS        comma separated origins allowed to call the API from a browser ("*" = any). Default: none.
    RATE_LIMIT_PER_MIN  max POST /ask per client per minute (0 = unlimited). Default: 60.
    TRUST_PROXY         "1" to take the client address from X-Forwarded-For (only behind a trusted reverse proxy).
    LOG_QUESTIONS       "1" to write the question text in the access log (off by default for privacy).
    LOG_LEVEL           INFO (default) | DEBUG | WARNING ...
    EMBED_BACKEND       auto | e5 | tfidf   (see search.py)
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

import pandas as pd
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from function import gov_admin_structure, warm_up
from search import get_searcher

__version__ = "2.1.0"

BASE = Path(__file__).parent
DATA_FILE = BASE / "gov_data.csv"

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("gov_api")
LOG_QUESTIONS = os.getenv("LOG_QUESTIONS", "0") == "1"
TRUST_PROXY = os.getenv("TRUST_PROXY", "0") == "1"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        log.warning("invalid %s, using %s", name, default)
        return default


# ---------------------------------------------------------------- rate limiting (in memory, per process)
class RateLimiter:
    """Sliding-window limiter: at most `limit` calls per `window` seconds for each key."""

    def __init__(self, limit: int, window: float = 60.0):
        self.limit, self.window = limit, window
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_gc = time.monotonic()

    def allow(self, key: str) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            if now - self._last_gc > self.window:          # forget clients that went quiet
                self._last_gc = now
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] > self.window]:
                    del self._hits[k]
            return True


limiter = RateLimiter(_int_env("RATE_LIMIT_PER_MIN", 60))


# ---------------------------------------------------------------- app
@asynccontextmanager
async def lifespan(app: FastAPI):
    warm_up()               # build the indexes once at start-up, not on the first request
    log.info("ready: backend=%s records=%d version=%s", get_searcher().backend, len(get_searcher().df), __version__)
    yield


app = FastAPI(
    title="Qena University - Administrative Structure API",
    version=__version__,
    description="Answers questions (Arabic) about the administrative structure of Qena Public University: "
                "the University President, Vice Presidents, Secretary General and the Deans, Vice Deans, "
                "Secretaries and Department Chairs / Supervisors of its faculties. Every answer carries its source.",
    lifespan=lifespan,
)

_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _origins:
    app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["GET", "POST"], allow_headers=["*"])

_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")


def _client_ip(request: Request) -> str:
    if TRUST_PROXY:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def guard(request: Request, call_next):
    """Request id, rate limit for /ask, security headers and one access-log line per request."""
    rid = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    if request.method == "POST" and request.url.path == "/ask" and not limiter.allow(_client_ip(request)):
        response = JSONResponse({"detail": "Too many requests, please slow down."}, status_code=429,
                                headers={"Retry-After": "60"})
    else:
        response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path == "/" or request.url.path.startswith("/static"):
        response.headers["Content-Security-Policy"] = _CSP
    log.info("%s %s %s %d %.0fms", rid, request.method, request.url.path, response.status_code,
             (time.perf_counter() - started) * 1000)
    return response


# ---------------------------------------------------------------- API
class AskRequest(BaseModel):
    model_config = ConfigDict(
        extra="ignore",      # extra fields (e.g. "domain") are accepted and ignored
        json_schema_extra={"example": {"question": "من هو وكيل الكلية لشؤون التعليم والطلاب؟",
                                       "faculty": "كلية التربية النوعية"}})
    question: str = Field(max_length=5000, description="The question, in Arabic. Several questions are allowed.")
    faculty: Optional[str] = Field(default=None, max_length=200, description="Faculty known from an earlier turn.")


class Source(BaseModel):
    url: str
    retrieved_at: str


class PartAnswer(BaseModel):
    question: str
    status: str
    answer: str
    sources: List[Source]


class AskResponse(BaseModel):
    status: str            # answered | needs_clarification | not_published | not_found
    answer: str
    sources: List[Source]
    faculty: Optional[str] = None
    answers: Optional[List[PartAnswer]] = Field(default=None)


@app.post("/ask", response_model=AskResponse, response_model_exclude_none=True)
def ask(req: AskRequest) -> dict:
    if not req.question.strip():
        return {"status": "needs_clarification", "answer": "ما السؤال الذي تريد طرحه؟", "sources": []}
    try:
        res = gov_admin_structure(req.question, req.faculty)
        log.info("ask status=%s%s", res["status"], f" q={req.question[:120]!r}" if LOG_QUESTIONS else "")
        return res
    except Exception:                               # never leak a stack trace to the client
        log.exception("ask failed (%d chars)", len(req.question))
        return {"status": "not_found", "answer": "حدث خطأ غير متوقع أثناء معالجة السؤال، حاول مرة أخرى.", "sources": []}


@app.get("/ask", response_model=AskResponse, response_model_exclude_none=True)
def ask_get(question: Optional[str] = None, faculty: Optional[str] = None) -> dict:
    """Same as POST /ask, with the question in the URL: /ask?question=...&faculty=..."""
    if question is None:
        return {"status": "needs_clarification",
                "answer": "Qena University Administrative Structure API is running. "
                          "Send POST /ask with JSON {\"question\": \"...\"} or GET /ask?question=... . Docs: /docs",
                "sources": []}
    return ask(AskRequest(question=question[:5000], faculty=(faculty or None) and faculty[:200]))


@lru_cache(maxsize=1)
def _data_cache(mtime: float) -> pd.DataFrame:
    return pd.read_csv(DATA_FILE, encoding="utf-8-sig").fillna("")


def _rows() -> pd.DataFrame:
    return _data_cache(DATA_FILE.stat().st_mtime)      # re-read only when gov_data.csv changes


@app.get("/health")
def health() -> dict:
    df = _rows()
    return {"status": "ok", "version": __version__, "search_backend": get_searcher().backend,
            "records": int(len(df)), "data_updated": str(df["scraped_at"].max())}


@app.get("/api/directory")
def directory() -> dict:
    """All rows of gov_data.csv for the directory tab in the UI."""
    return {"rows": _rows().to_dict(orient="records")}


@app.get("/api/faculties")
def faculties() -> dict:
    df = _rows()
    return {"faculties": [c for c in dict.fromkeys(df["college"]) if c != "-"]}


# ---------------------------------------------------------------- web UI
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(BASE / "static" / "index.html")
