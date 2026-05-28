# prebuy convenience targets — see plan.md Phase 10.4.
.PHONY: help venv test lint demo up down logs rebuild backup shell

help:
	@echo "make venv     - one-time: create .venv and install runtime + dev deps"
	@echo "make test     - run pytest from .venv (Pass 1 checks)"
	@echo "make lint     - run ruff check"
	@echo "make demo     - seed a fictional demo profile so the dashboard is populated"
	@echo "make up       - build + start prebuy in Docker"
	@echo "make down     - stop prebuy"
	@echo "make logs     - tail prebuy container logs"
	@echo "make rebuild  - rebuild image and restart"
	@echo "make backup   - snapshot SQLite db to backups/ via scripts/backup_sqlite.sh"
	@echo "make shell    - shell into running prebuy container"

venv:
	python3 -m venv .venv
	./.venv/bin/pip install --upgrade pip
	./.venv/bin/pip install -r requirements-dev.txt

test:
	@test -d .venv || (echo "run 'make venv' first" && exit 1)
	./.venv/bin/pytest tests/ -v

lint:
	@test -d .venv || (echo "run 'make venv' first" && exit 1)
	./.venv/bin/ruff check app/ tests/

up:
	docker compose up -d --build
	@echo "prebuy is up at http://localhost:8501"

down:
	docker compose down

logs:
	docker compose logs -f --tail=200 prebuy

rebuild:
	docker compose down
	docker compose build --no-cache
	docker compose up -d

backup:
	@./scripts/backup_sqlite.sh

shell:
	docker compose exec prebuy /bin/bash

demo:
	@test -d .venv || (echo "run 'make venv' first" && exit 1)
	DB_PATH=data/prebuy.db ./.venv/bin/python scripts/seed_demo.py
	@echo "demo data seeded into data/prebuy.db — run 'make up' then open http://localhost:8501"
