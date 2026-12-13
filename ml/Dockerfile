# Trainer + MLflow UI image: offline training, the registry lifecycle and the `training` queue.
# The API image never installs any of this; it only reads the manifest the trainer exports.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    MLFLOW_DISABLE_AGENT_HINT=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml /tmp/ml-pyproject.toml
RUN python -c "import tomllib; p = tomllib.load(open('/tmp/ml-pyproject.toml', 'rb'))['project']; print('\n'.join(p['dependencies'] + p['optional-dependencies']['train']))" > /tmp/requirements.txt \
    && pip install --upgrade pip && pip install -r /tmp/requirements.txt

# Only `ml.registry.setup` needs these, to download the public training datasets.
RUN pip install "datasets>=3.0.0" "huggingface-hub>=0.25.0"

# The ml/ source is mounted at /app/ml by docker compose (same path in every ML container, so
# MLflow's stored artifact paths stay valid).
CMD ["celery", "-A", "ml.registry.worker", "worker", "-Q", "training", "--concurrency", "1", "--loglevel", "INFO"]
