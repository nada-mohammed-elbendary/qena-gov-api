# Qena Public University — Administrative Structure API & Dataset

Answers questions about the administrative structure of Qena Public University (University President, Vice Presidents, Secretary General, and the Deans, Vice Deans, Secretaries, Department Chairs, and Supervisors across all 18 faculties) based on `gov_data.csv` (231 curated records).

## Folder Contents

| File / Folder | Purpose |
|---|---|
| `app.py` | FastAPI service: `POST /ask`, `GET /health`, web UI at `/`, rate limiting, security headers, access log. |
| `function.py` | `gov_admin_structure(question, faculty=None)` returning `status`, `answer`, and `sources`. |
| `search.py` | Row-to-sentence chunking, Arabic normalization, BM25, vector search, and Reciprocal Rank Fusion (RRF). |
| `static/index.html` | Web UI (chat + directory). |
| `gov_data.csv` | Curated, search-ready dataset (231 records). |
| `gov_sample_10.csv`, `coverage.csv` | 10-row sample; coverage per faculty (named / unpublished / unresolved roles). |
| `inputs/` | Manual inputs: `review.csv`, `sources.csv`, `faculties.csv`, `labels.json`. |
| `build.py` | Rebuilds `gov_data.csv`, `gov_sample_10.csv`, `coverage.csv` from `inputs/` (reproducible, checked in CI). |
| `scrape.py` | Fetches the approved source pages/PDFs; writes `raw_data.csv`, `scrape_issues.csv` and **`scrape_changes.csv`** (lines added/removed since the previous run). |
| `check_data.py` | Data-quality audit -> `data_quality_report.csv` (`--strict` fails on malformed data). |
| `test_questions.json` + `run_tests.py` | The 30 reference questions (gate: non-zero exit code on any mismatch). |
| `test_extra.py` | 45 behaviour checks: several questions per message, aliases/typos, scope limits, regressions. |
| `test_generated.py` | One question generated from **every** record of the dataset (383 questions). |
| `test_api.py`, `test_tools.py` | pytest: HTTP layer, rate limit, security headers; data tools; build reproducibility. |
| `Dockerfile`, `.dockerignore`, `Makefile`, `.github/workflows/ci.yml` | Container (non-root, health check), shortcuts, CI. |
| `requirements*.txt` | Pinned runtime / optional e5 / data-team / dev dependencies. |

## Setup & Running the API

```sh
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8001        # or: make run
```

No API keys or `.env` file are required. Open `http://localhost:8001` for the web UI and `/docs` for the API docs.
Docker: `docker build -t qena-gov . && docker run -p 8001:8001 qena-gov`.
Tests: `pip install -r requirements-dev.txt && make test`. Data team: `pip install -r requirements-data.txt`.

### Configuration (environment variables, all optional)

| Variable | Default | Meaning |
|---|---|---|
| `EMBED_BACKEND` | `auto` (`tfidf` in Docker) | `tfidf` (no download, deterministic) or `e5` (`pip install -r requirements-e5.txt`; downloads `multilingual-e5-small`). `/health` reports the active one. |
| `RATE_LIMIT_PER_MIN` | `60` | Max `POST /ask` per client per minute; `0` disables. Over the limit -> HTTP `429` + `Retry-After`. |
| `TRUST_PROXY` | `0` | `1` = take the client address from `X-Forwarded-For` (only behind a reverse proxy you control). |
| `CORS_ORIGINS` | *(none)* | Comma-separated origins allowed to call the API from a browser (`*` = any). The bundled UI is same-origin and needs none. |
| `LOG_QUESTIONS` | `0` | `1` logs the question text (off by default for privacy). |
| `LOG_LEVEL` | `INFO` | Python logging level. |

## Request & Response (`POST /ask`)

`POST /ask` accepts JSON with required `question` and optional `faculty` (when known from an earlier turn). Extra fields such as `domain` are accepted and ignored. All responses return HTTP 200 with the outcome in `status`.

```sh
curl -X POST http://localhost:8001/ask -H "Content-Type: application/json" \
  -d '{"question": "من هو وكيل الكلية لشؤون التعليم والطلاب؟", "faculty": "كلية التربية النوعية"}'
```

```json
{
  "status": "answered",
  "answer": "وكيل كلية التربية النوعية لشئون التعليم والطلاب — أحمد حلمي.",
  "sources": [
    {
      "url": "https://www.svu.edu.eg/ar/رئيس-جامعة-قنا-يشهد-إبداعات-طلاب-الترب/",
      "retrieved_at": "2026-12-04"
    }
  ]
}
```

| `status` | Meaning | `sources` |
|---|---|---|
| `answered` | Documented answer found | Official page URL(s) and `retrieved_at` |
| `needs_clarification` | Faculty is missing or unrecognized | `[]` |
| `not_published` | Role exists, but holder name is not published in the official source | Reviewed official page URL and `retrieved_at` |
| `not_found` | No documented record found or question is out of scope | `[]` |

### What the question parser understands

- **Several questions in one message** — separated by `؟`, a new line, `،` or `و` before a new question/role
  (e.g. `مين رئيس الجامعة وعميد كلية العلوم؟`). Each question is answered; the answers are numbered in `answer`
  and listed one by one in the extra field `answers` (`question`, `status`, `answer`, `sources`).
  The overall `status` is `answered` if at least one part was answered. A faculty named in one part is shared with
  neighbouring parts (`عميد كلية الهندسة ووكيلها`). Up to 6 questions per message.
- Faculties and departments chained with `و` are answered one by one even when the word `كلية` / `قسم` is not repeated: `عميد كلية الطب والهندسة`, `مين عميد الطب و مين عميد الهندسة`, `رئيس قسم الفيزياء والكيمياء`.
- `عميد كلية العلوم وكلية الهندسة` is expanded to one answer per faculty.
- Short and misspelled faculty / department names: `كلية حاسبات`, `كلية علوم`, `كلية طب بيطري`, `كلية الهندسا`, `قسم الجيولوجيه`.
- Counts and lists: `كام كلية في الجامعة؟`, `كام قسم في كلية العلوم؟`, `قيادات كلية الحقوق`, `الإدارة العليا للجامعة`,
  `قسم الجيولوجيا تابع لأي كلية؟`.
- People by full or partial name (`مين الدكتور محمد يوسف؟`; several matches → `needs_clarification` with the options).
- Greetings / thanks get a short help text (`needs_clarification`, no sources).
- The response also contains `faculty` (official name of the faculty the answer was about, when there is one) so a client can
  send it back as `faculty` for follow-up questions (`ووكيلها؟`). The UI does this automatically.

### What the service refuses to guess

These get an explicit answer instead of an unrelated record:

| Question | Response |
|---|---|
| Another university (`جامعة القاهرة`, `جامعة المنيا`, ...) | `not_found` — "this service covers Qena University only". `جامعة جنوب الوادي` is accepted: it is the former name of Qena University (the site is `svu.edu.eg`). |
| Statistics, fees, schedules, contact details (`كم عدد طلاب كلية الطب؟`, `رسوم ...`) | `not_found` — "administrative structure only". |
| Text with no Arabic letters (English, symbols, code) | `needs_clarification` — "please write the question in Arabic". Greetings (`hello`) still get the help text. |
| A role whose holder is not in the data (e.g. the Dean of Pharmacy) | `not_found` with the fixed wording required by reference question Q29. `coverage.csv` lists every unresolved role. |

### API Behavior Notes

- If `question` explicitly names a faculty, it takes precedence over the `faculty` parameter.
- University-level queries (President, Vice Presidents, Secretary General) ignore `faculty`.
- Multi-holder roles (e.g., asking for Vice Presidents without specifying a sector) return all matching holders.
- Requests with `question` longer than 5000 characters are rejected (`422`); messages longer than 800 characters are truncated before parsing. Unexpected errors return `not_found` instead of HTTP 500 (the stack trace stays in the server log).
- HTTP codes: `200` for every outcome of a valid request, `422` for an invalid body, `429` when rate limited.
- Every response carries `X-Request-ID` (it also appears in the server's access log); the UI is served with a Content-Security-Policy and `X-Frame-Options: DENY`.
- `GET /api/directory` and `GET /api/faculties` feed the UI. CORS is **off** unless `CORS_ORIGINS` is set. The rate limiter is per process and in memory: with several workers/replicas put a shared limiter (e.g. at the reverse proxy) in front.
- Routing between the public and national universities is handled by the integration layer; this API covers Qena Public University only.

## Data Pipeline & Maintenance

### Rebuilding the dataset (`build.py`)

```sh
python build.py
```

Reads `inputs/` (no internet connection required, does not read `raw_data.csv`) and regenerates `gov_data.csv`, `gov_sample_10.csv`, and `coverage.csv`. Stops with a descriptive error if any input is inconsistent.

- **`inputs/review.csv`** (edited manually with UTF-8 encoding):
  - `excerpt` and `name_as_published`: published evidence text and exact name inside it (`build.py` enforces `name_as_published in excerpt` for `named` rows).
  - `approved_spelling`: normalized/unified Arabic spelling when needed.
  - `role` and `title`: role-type code (defined in `inputs/labels.json`) and full official Arabic title.
  - `decision`: `named`, `not_published`, `department_only`, or `hold`.
  - `note`: optional review note (reasons for any `hold` decisions).
- The source list (`inputs/sources.csv`) and initial review were prepared with AI assistance and verified against official university sources (as of 4 December 2026).

### Refreshing raw scrapes (`scrape.py`)

```sh
python scrape.py
```

Downloads each URL in `inputs/sources.csv` (HTML or PDF; `#page=N` reads only that page) and overwrites `raw_data.csv` and `scrape_issues.csv`. Any new source must be added to `inputs/sources.csv` before referencing it in `inputs/review.csv`.

### Checking data quality (`check_data.py`)

```sh
python check_data.py            # writes data_quality_report.csv
python check_data.py --strict   # exit 1 on malformed data (used in CI)
```

`ERROR` = malformed file. `REVIEW` = suspicious, confirm against the official page (a person who is both a dean/vice dean
and a department chair, repeated words in a name, two holders for one title, university leadership cited from a news
article, faculties with unresolved roles). `INFO` = coverage numbers. The report does **not** change the data: corrections go
in `inputs/review.csv`, then `python build.py`.

### Releasing a new data refresh

1. `python scrape.py` -> read `scrape_changes.csv` (what changed on the website) and `scrape_issues.csv` (pages that failed).
2. Update `inputs/review.csv` / `inputs/sources.csv`, then `python build.py` and `python check_data.py`.
3. `make test` — all five suites must pass before deploying.
