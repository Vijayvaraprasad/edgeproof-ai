UV ?= uv
NPM ?= npm
DOCKER ?= docker

.PHONY: install lint typecheck test format format-check build dev db-upgrade db-seed compose-config ci eval-diagnosis-validate

install:
	$(UV) sync --locked
	$(NPM) ci

lint:
	$(UV) run --locked ruff check backend evals
	$(NPM) run lint

typecheck:
	$(UV) run --locked mypy
	$(NPM) run typecheck

test:
	$(UV) run --locked pytest
	$(UV) run --locked python -m evals.diagnosis.dataset
	$(NPM) test

format:
	$(UV) run --locked ruff format backend evals
	$(NPM) run format

format-check:
	$(UV) run --locked ruff format --check backend evals
	$(NPM) run format:check

build:
	$(NPM) run build

dev:
	$(DOCKER) compose up --build

db-upgrade:
	$(UV) run --locked alembic -c backend/alembic.ini upgrade head

db-seed: db-upgrade
	$(UV) run --locked python -m edgeproof.application.seed_cli --seed 2026

compose-config:
	$(DOCKER) compose config --quiet

eval-diagnosis-validate:
	$(UV) run --locked python -m evals.diagnosis.dataset

ci: install format-check lint typecheck test build compose-config
