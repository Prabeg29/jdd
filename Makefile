.DEFAULT_GOAL := help
.PHONY: help sync lint format test db-up db-down validate-config edit-companies edit-screening edit-profile build

help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-16s %s\n", $$1, $$2}'

sync: ## Install dependencies into .venv
	uv sync

lint: ## Ruff lint and format check, mypy type check
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

format: ## Apply ruff fixes and formatting
	uv run ruff check --fix .
	uv run ruff format .

db-up: ## Start local Postgres and wait until healthy
	docker compose up -d --wait

db-down: ## Stop local Postgres
	docker compose down

test: db-up ## Run the test suite (starts local Postgres)
	uv run pytest

validate-config: ## Validate config/pipeline.yaml and the example inputs
	uv run python scripts/validate_config.py

edit-companies: ## Edit the company list in S3, uploading only if valid
	uv run python scripts/cli.py edit companies

edit-screening: ## Edit the screening rules in S3, uploading only if valid
	uv run python scripts/cli.py edit screening

edit-profile: ## Edit the resume and preferences in S3, uploading only if valid
	uv run python scripts/cli.py edit profile

IMAGE ?= job-discovery:latest

build: ## Build the Lambda image (x86_64) with hash-pinned dependencies
	docker build --platform linux/amd64 --target runner -t $(IMAGE) .
