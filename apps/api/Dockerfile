FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# libgomp1: LightGBM. postgresql-client-16: pg_dump for the backup taken before a demo reset; its
# major version matches the postgres:16 service, so that image's pg_restore can read the dumps
# (Debian's own client is newer). It comes from the PostgreSQL project's apt repository.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 ca-certificates postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY src ./src
COPY alembic.ini ./
COPY alembic ./alembic

RUN pip install --upgrade pip && pip install --no-cache-dir -e ".[dev]"

EXPOSE 8000

CMD ["uvicorn", "lumen_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
