"""pytest: the HTTP layer (app.py) - run with  python -m pytest -q test_api.py"""
import logging
import os

os.environ.setdefault("EMBED_BACKEND", "tfidf")
os.environ["RATE_LIMIT_PER_MIN"] = "0"             # the limiter has its own test below

import pytest
from fastapi.testclient import TestClient

import app as A

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("gov_api").setLevel(logging.WARNING)


@pytest.fixture(scope="module")
def client():
    with TestClient(A.app) as c:                   # runs the lifespan (index warm-up)
        yield c


def ask(client, q, faculty=None):
    r = client.post("/ask", json={"question": q, "faculty": faculty})
    assert r.status_code == 200
    return r.json()


def test_health(client):
    j = client.get("/health").json()
    assert j["status"] == "ok" and j["records"] == 231 and j["search_backend"] in ("tfidf", "e5")
    assert j["data_updated"] and j["version"]


def test_answered_has_sources_and_faculty(client):
    j = ask(client, "مين عميد كلية العلوم؟")
    assert j["status"] == "answered" and "خالد بن الوليد" in j["answer"]
    assert j["faculty"] == "كلية العلوم"
    assert j["sources"] and j["sources"][0]["retrieved_at"]


def test_follow_up_uses_faculty_field(client):
    j = ask(client, "مين وكيلها للدراسات العليا؟", "كلية الحقوق")
    assert j["status"] == "answered" and "عبد الباري" in j["answer"]


def test_several_questions_return_answers_list(client):
    j = ask(client, "مين عميد كلية الطب والهندسة؟")
    assert [a["status"] for a in j["answers"]] == ["answered", "answered"]


@pytest.mark.parametrize("q,status", [("", "needs_clarification"), ("   ", "needs_clarification"),
                                       ("مين رئيس جامعة القاهرة؟", "not_found"), ("كم عدد طلاب كلية الطب؟", "not_found"),
                                       ("hello", "needs_clarification"), ("🙂🙂🙂", "needs_clarification")])
def test_odd_input_never_fails(client, q, status):
    assert ask(client, q)["status"] == status


def test_validation_errors(client):
    assert client.post("/ask", json={}).status_code == 422
    assert client.post("/ask", json={"question": None}).status_code == 422
    assert client.post("/ask", json={"question": "ا" * 5001}).status_code == 422
    assert client.post("/ask", content="not json", headers={"content-type": "application/json"}).status_code == 422


def test_long_message_is_truncated_not_rejected(client):
    assert ask(client, "مين عميد كلية الطب؟ " * 100)["status"] in ("answered", "needs_clarification")


def test_extra_fields_ignored(client):
    r = client.post("/ask", json={"question": "مين رئيس الجامعة؟", "domain": "gov_admin", "x": 1})
    assert r.status_code == 200 and r.json()["status"] == "answered"


def test_internal_error_is_hidden(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret internals")
    monkeypatch.setattr(A, "gov_admin_structure", boom)
    r = client.post("/ask", json={"question": "مين عميد كلية الطب؟"})
    assert r.status_code == 200 and "secret" not in r.text and r.json()["status"] == "not_found"


def test_security_headers_and_request_id(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-request-id"]


def test_static_does_not_leak_files(client):
    assert client.get("/static/index.html").status_code == 200
    for path in ("/static/../gov_data.csv", "/static/%2e%2e/app.py", "/static/..%2fapp.py"):
        assert client.get(path).status_code == 404


def test_directory_endpoints(client):
    assert len(client.get("/api/directory").json()["rows"]) == 231
    f = client.get("/api/faculties").json()["faculties"]
    assert len(f) == 18 and "-" not in f


def test_no_cors_by_default(client):
    r = client.options("/ask", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers


def test_rate_limit(client):
    old = A.limiter.limit
    A.limiter.limit = 3
    A.limiter._hits.clear()
    try:
        codes = [client.post("/ask", json={"question": "مين رئيس الجامعة؟"}).status_code for _ in range(5)]
    finally:
        A.limiter.limit = old
        A.limiter._hits.clear()
    assert codes == [200, 200, 200, 429, 429]
    assert client.get("/health").status_code == 200        # only /ask is limited


def test_rate_limiter_window():
    lim = A.RateLimiter(2, window=0.2)
    assert lim.allow("a") and lim.allow("a") and not lim.allow("a") and lim.allow("b")
    import time
    time.sleep(0.25)
    assert lim.allow("a")
