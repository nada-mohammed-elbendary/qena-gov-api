# Changelog

## 2.1.0
### Fixed (wrong or incomplete answers)
- A question naming several faculties/departments no longer drops some of them when `كلية`/`قسم` is not repeated
  (`عميد كلية الطب والهندسة`, `مين عميد الطب و مين عميد الهندسة`, `رئيس قسم الفيزياء والكيمياء`).
- Questions about another university (`جامعة القاهرة`, ...) are no longer answered with Qena University's record.
  (`جامعة جنوب الوادي` stays accepted: former name of Qena University.)
- `كم عدد طلاب كلية الطب؟` (and fees / schedules / contact details) no longer returns the Vice Dean for Student Affairs.
- Department names containing topic words (`قسم تكنولوجيا التعليم والمعلومات`, `قسم الدراسات الإسلامية`,
  `قسم التعليم الطبي`) are no longer mistaken for a vice-dean question.
- A department with a scientific and an administrative supervisor returns both unless the question asks for one.
- `أمين عام كلية X` is the faculty secretary, not the University Secretary General.
- English / symbol-only input gets a clear "please write in Arabic" reply.

### Added
- API: rate limiting (429), request ids, access log, security headers + CSP, input size limit, configurable CORS (off by default),
  cached directory endpoints, richer `/health` (`version`, `data_updated`).
- UI: friendly messages for 429/422/network errors, send button always re-enabled, dynamic "updated on" badge, ARIA labels,
  safe handling of malformed source URLs.
- Data tools: `check_data.py` (quality report), `scrape.py` change report (`scrape_changes.csv`).
- Tests: `test_generated.py` (383 questions from the data), `test_api.py`, `test_tools.py`, 45 behaviour checks;
  `run_tests.py` now exits non-zero on failure. CI workflow, Makefile.
- Packaging: pinned and split requirements, Dockerfile runs as non-root with a health check and no PyTorch.

### Unchanged
- `gov_data.csv`, `coverage.csv` and the reference questions (30/30 status and source; 28 answers word-for-word, 1 same words in
  another order, 1 documented wording difference).
