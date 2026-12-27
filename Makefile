.PHONY: start install web schema check e2e dev-api dev-web

install:
	uv sync --frozen
	npm --prefix apps/web ci --no-fund --no-audit

web:
	npm --prefix apps/web run build

start: install web
	uv run --frozen python start.py

schema:
	uv run --frozen python -m backend.api
	npm --prefix apps/web run generate

check:
	uv run --frozen ruff check backend tests start.py start_pof.py
	uv run --frozen ruff format --check backend tests start.py start_pof.py
	uv run --frozen pytest -q
	npm --prefix apps/web run build

e2e:
	npm --prefix apps/web run e2e

dev-api:
	uv run --frozen alembic upgrade head
	uv run --frozen uvicorn backend.api:create_app --factory --host 127.0.0.1 --port 8901 --reload --reload-dir backend --no-access-log

dev-web:
	npm --prefix apps/web run dev
