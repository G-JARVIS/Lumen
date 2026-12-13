.PHONY: up down logs test lint migrate data train-categorizer

# The ML virtual environment's Python (README, "ML artifacts"), or else the one on the PATH.
ML_PY := $(firstword $(wildcard ml/.venv/Scripts/python.exe ml/.venv/bin/python .venv/Scripts/python.exe .venv/bin/python) python)
SERVED_MODEL := ml/artifacts/categorizer/model_a_v3.joblib

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f

test:
	docker compose run --rm --no-deps api pytest
	cd apps/web && npm run typecheck && npm test && npm run build

lint:
	docker compose run --rm --no-deps api ruff check src tests
	docker compose run --rm --no-deps api black --check src tests
	docker compose run --rm --no-deps api mypy src
	cd apps/web && npm run lint && npm run format:check

# By hand, after a backup: this also runs the migrations that `docker compose up` refuses.
migrate:
	docker compose run --rm migrate alembic upgrade head

# Needs the downloaded datasets: $(ML_PY) -m ml.data.download --dataset <name>
data:
	$(ML_PY) -m ml.data.build_dataset
	$(ML_PY) -m ml.models.categorizer.prepare_data

# Trains the model the API serves, into ml/artifacts/_scratch/. Installs it only if there is none.
train-categorizer:
	$(ML_PY) -m ml.models.categorizer.finalize_v3
	@new=ml/artifacts/_scratch/categorizer_finalize_v3/$(SERVED_MODEL); \
	if [ -e $(SERVED_MODEL) ]; then echo "Kept the existing $(SERVED_MODEL). The new model is $$new"; \
	else cp $$new $(SERVED_MODEL) && echo "Installed $(SERVED_MODEL)"; fi
