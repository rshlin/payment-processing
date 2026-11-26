.PHONY: install fmt lint test infra test-int

install:
	uv sync

fmt:
	uv run ruff format
	uv run ruff check --fix

lint:
	uv run ruff check
	uv run ruff format --check
	uv run mypy
	uv run lint-imports
	uv run python scripts/check_comments.py src tests scripts

test:
	uv run pytest tests/unit

infra:
	docker compose up -d --wait postgres rabbitmq

test-int:
	uv run pytest tests/integration
