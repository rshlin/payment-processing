.PHONY: install fmt lint test infra test-int migrate gen check-gen up down e2e

E2E = docker compose -f docker-compose.yml -f docker-compose.e2e.yml

install:
	uv sync

fmt:
	uv run ruff check --fix
	uv run ruff format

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

test-int: migrate
	uv run pytest tests/integration

migrate:
	uv run alembic upgrade head

gen:
	uv run fastapi-codegen --input src/payments/api/openapi.yaml --output src/payments/api/generated \
		--template-dir codegen --output-model-type pydantic_v2.BaseModel --python-version 3.13 \
		--use-annotated --strict-nullable --disable-timestamp
	uv run ruff check --fix --select F401 src/payments/api/generated
	uv run ruff format src/payments/api/generated

check-gen:
	$(MAKE) gen && git diff --exit-code -- src/payments/api/generated

up:
	docker compose up -d --build --wait

down:
	docker compose down -v --remove-orphans

e2e:
	$(E2E) up -d --build --wait
	$(E2E) run --rm newman
