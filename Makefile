.PHONY: help setup governance fixtures de ds api ui test lint audit all

PYTHON := .venv/bin/python
PYTEST := .venv/bin/pytest
RUFF := .venv/bin/ruff
DB_PATH := data/secop.duckdb

help:
	@echo "SECOP Intelligence — Comandos principales:"
	@echo "  make governance   - Verifica las 4 reglas inquebrantables del workspace"
	@echo "  make fixtures     - Regenera muestras estratificadas determinísticas (<1MB)"
	@echo "  make de           - Ejecuta ingesta Bronze + dbt build + dbt test"
	@echo "  make ds           - Ejecuta batch DS (Entity Resolution + Red Flags + Hybrid Search + Evals)"
	@echo "  make audit        - Ejecuta las 3 skills de auditoría (schema, red-flags, rag-grounding)"
	@echo "  make test         - Ejecuta toda la suite pytest y ruff"
	@echo "  make api          - Inicia FastAPI en puerto 8000"
	@echo "  make ui           - Compila frontend React/TypeScript"
	@echo "  make all          - Ejecuta pipeline completo + auditorías + pruebas"

governance:
	$(PYTHON) scripts/check_governance.py

fixtures:
	$(PYTHON) fixtures/generate_fixtures.py

de:
	$(PYTHON) -m data_engineering.orchestration.pipeline --fixtures-dir fixtures --data-dir data

ds:
	$(PYTHON) -m data_science.run_batch --db-path $(DB_PATH) --data-dir data --fixtures-dir fixtures

audit:
	$(PYTHON) -m data_engineering.orchestration.audit_schema --fixtures-dir fixtures --contracts-dir contracts --db-path $(DB_PATH)
	$(PYTHON) -m data_science.red_flags.validate_flags --db-path $(DB_PATH) --fixtures-dir fixtures
	$(PYTHON) -m data_science.evals.verify_rag --db-path $(DB_PATH) --questions fixtures/rag_eval_questions.json

lint:
	$(RUFF) check .

test:
	$(PYTEST)

api:
	SECOP_DB_PATH=$(DB_PATH) .venv/bin/uvicorn software.backend.app.main:app --host 0.0.0.0 --port 8000 --reload

ui:
	npm --prefix software/frontend run typecheck && npm --prefix software/frontend run build

all: governance de ds audit lint test ui
