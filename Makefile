PYTHON ?= python
PYTEST ?= pytest

.PHONY: setup lint type test nb synth api web up down psql migrate db-test demo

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
	uvicorn api.app:app --host 0.0.0.0 --port 8000 --reload

demo:
	bash scripts/demo.sh

web:
	cd web && npm run dev

up:
	docker compose up -d

down:
	docker compose down

psql:
	docker compose exec postgis psql -U $${POSTGRES_USER:-urjax} -d $${POSTGRES_DB:-urjax}

migrate:
	alembic -c db/alembic.ini upgrade head

db-test:
	$(PYTEST) -q tests/db
