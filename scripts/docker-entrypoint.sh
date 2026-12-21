#!/bin/sh
# EduNotes backend container entrypoint.
# Applies the (additive, non-destructive) Alembic migrations, then starts the API.
# Set RUN_MIGRATIONS_ON_START=false to manage migrations manually.
set -eu

if [ "${RUN_MIGRATIONS_ON_START:-true}" = "true" ]; then
  echo "[entrypoint] applying database migrations (alembic upgrade head)"
  alembic upgrade head
else
  echo "[entrypoint] RUN_MIGRATIONS_ON_START=false - skipping migrations"
fi

# One worker on purpose: the rate limiter and the background pipeline tracker are in-process.
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
