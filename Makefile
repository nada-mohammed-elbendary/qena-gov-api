.PHONY: install run test build check-data docker
PY ?= python

install:            ## API + dev/test dependencies
	$(PY) -m pip install -r requirements-dev.txt

run:                ## start the API + web UI on http://localhost:8001
	uvicorn app:app --host 0.0.0.0 --port 8001

test:               ## the whole test-suite (all must pass)
	$(PY) run_tests.py
	$(PY) test_extra.py
	$(PY) test_generated.py
	$(PY) -m pytest -q test_api.py test_tools.py

build:              ## rebuild gov_data.csv / coverage.csv from inputs/
	$(PY) build.py

check-data:         ## data-quality report -> data_quality_report.csv
	$(PY) check_data.py

docker:
	docker build -t qena-gov . && docker run --rm -p 8001:8001 qena-gov
