PYTHON ?= python
PYTEST ?= pytest

.PHONY: setup lint type test nb synth api web

setup:
	$(PYTHON) -m pip install -e ".[dev]"

lint:
	ruff check evplan tests
	ruff format --check evplan tests

type:
	mypy evplan

test:
	$(PYTEST) -q --cov=evplan --cov-report=term-missing

nb:
	$(PYTEST) --nbmake notebooks/*.ipynb

synth:
	$(PYTHON) -m evplan.synth

api:
	uvicorn evplan.api.app:app --host 0.0.0.0 --port 8000 --reload

web:
	cd web && npm run dev
