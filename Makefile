.PHONY: help install dev test lint fmt migrate seed run docker-up docker-down clean

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-15s\033[0m %s\n",$$1,$$2}'

install:  ## Install dev dependencies
	pip install -r requirements/dev.txt

dev:  ## Start dev server
	flask run --debug

test:  ## Run tests
	pytest -v

cov:  ## Run tests with coverage
	pytest --cov=app --cov-report=term-missing --cov-fail-under=75

lint:  ## Lint
	ruff check app tests

fmt:  ## Format
	ruff format app tests
	ruff check --fix app tests

migrate:  ## Create a migration (msg=...)
	flask db migrate -m "$(msg)"

upgrade:  ## Apply migrations
	flask db upgrade

seed:  ## Seed platform + demo tenant
	flask seed-platform
	flask seed-demo-tenant

run:  ## Run dev server
	flask run --host 0.0.0.0 --port 5000

docker-up:
	docker compose up -d

docker-down:
	docker compose down

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	rm -rf .pytest_cache .coverage htmlcov .ruff_cache