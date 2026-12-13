.PHONY: up down logs test lint migrate data train-categorizer

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f

test:
	docker compose run --rm --no-deps api pytest
	cd apps/web && npm run typecheck && npm run build

lint:
	docker compose run --rm --no-deps api ruff check src tests
	docker compose run --rm --no-deps api black --check src tests
	docker compose run --rm --no-deps api mypy src
	cd apps/web && npm run lint && npm run format:check

# By hand, after a backup: this also runs the migrations that `docker compose up` refuses.
migrate:
	docker compose run --rm migrate alembic upgrade head

data:
	@if [ -x ml/.venv/Scripts/python.exe ]; then PY=ml/.venv/Scripts/python.exe; \
	elif [ -x ml/.venv/bin/python ]; then PY=ml/.venv/bin/python; \
	elif [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe; \
	elif [ -x .venv/bin/python ]; then PY=.venv/bin/python; \
	else PY=python; fi; \
	$$PY -m ml.data.build_dataset

train-categorizer:
	@if [ -x ml/.venv/Scripts/python.exe ]; then PY=ml/.venv/Scripts/python.exe; \
	elif [ -x ml/.venv/bin/python ]; then PY=ml/.venv/bin/python; \
	elif [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe; \
	elif [ -x .venv/bin/python ]; then PY=.venv/bin/python; \
	else PY=python; fi; \
	$$PY -m ml.models.categorizer.finalize_model_a

