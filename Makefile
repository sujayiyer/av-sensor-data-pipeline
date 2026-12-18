# One entry point for every task. Run `make help` to list targets.
SHELL := /bin/bash
UV ?= uv
# See pyproject [tool.pytest]: import the package from src/ without relying on the .pth file.
export PYTHONPATH := $(CURDIR)/src

# Load settings from .env when it exists (see .env.example and src/pipeline/config.py).
ifneq (,$(wildcard .env))
include .env
export
endif

# `make demo` runs the whole pipeline on the synthetic fixture, no download needed.
DEMO_ENV := DATAROOT=tests/fixtures/nuscenes-tiny NUSCENES_VERSION=v1.0-tiny \
	LAKE_URI=data/demo/lake WAREHOUSE_PATH=data/demo/warehouse.duckdb
PIPELINE := $(UV) run python -m pipeline.cli
COMPOSE ?= docker compose
MINIO_API_PORT ?= 9000

.DEFAULT_GOAL := help
.PHONY: help setup download up down logs test lint format fixture ingest silver build pipeline dashboard demo

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  make %-10s %s\n", $$1, $$2}'

setup: ## Create .venv with Python 3.11 and all dependencies
	$(UV) sync

.env:
	cp .env.example .env
	@echo "Created .env from .env.example - change the passwords before sharing anything."

download: ## Check/extract nuScenes v1.0-mini into data/ (prints instructions if missing)
	$(UV) run python -m pipeline.ingest.download

up: .env ## Start Postgres + MinIO and wait until both are healthy
	$(COMPOSE) up -d --wait postgres
	$(COMPOSE) up -d minio
	@echo -n "Waiting for MinIO"; for i in $$(seq 1 30); do \
	  curl -sf http://localhost:$(MINIO_API_PORT)/minio/health/live >/dev/null && echo " ready" && exit 0; \
	  echo -n "."; sleep 1; done; echo " MinIO did not become healthy"; exit 1

down: ## Stop containers (data volumes are kept)
	$(COMPOSE) down

logs: ## Follow container logs
	$(COMPOSE) logs -f

test: ## Run the test suite
	$(UV) run pytest

lint: ## Lint and check formatting
	$(UV) run ruff check .
	$(UV) run ruff format --check .

format: ## Auto-fix lint and formatting
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

fixture: ## Regenerate the tiny synthetic test dataset
	$(UV) run python scripts/make_fixture.py

ingest: ## raw -> bronze: Parquet tables + point clouds in the lake (LAKE_URI)
	$(PIPELINE) ingest

silver: ## bronze -> silver: validate (pandera), quarantine bad rows
	$(PIPELINE) silver

demo: ## Run the pipeline end to end on the synthetic fixture (no download)
	$(DEMO_ENV) $(PIPELINE) ingest
	$(DEMO_ENV) $(PIPELINE) silver
	$(DEMO_ENV) $(PIPELINE) build

build: ## silver -> gold: dbt models + tests in DuckDB, then the DQ summary
	$(PIPELINE) build

pipeline: ingest silver build ## Run ingest, silver and build in order

dashboard: ## Streamlit dashboard (Phase 5)
	@echo "Coming in Phase 5: Streamlit dashboard."
