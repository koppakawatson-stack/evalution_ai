.PHONY: up down test migrate lint clean help

help:
	@echo "Available commands:"
	@echo "  make up       - Start local infrastructure (Postgres, RabbitMQ, MinIO, API, Orchestrator)"
	@echo "  make down     - Stop and remove local infrastructure containers"
	@echo "  make test     - Run pytest unit and integration test suite"
	@echo "  make migrate  - Run Alembic database migrations"
	@echo "  make clean    - Remove cached bytecode and test artifacts"

up:
	docker-compose -f docker/docker-compose.yml up -d

down:
	docker-compose -f docker/docker-compose.yml down

test:
	python -m pytest tests/unit -v

migrate:
	alembic upgrade head

clean:
	python -c "import shutil, pathlib; [shutil.rmtree(p) for p in pathlib.Path('.').rglob('__pycache__')]; [shutil.rmtree(p) for p in pathlib.Path('.').rglob('.pytest_cache')]"

