#!/bin/sh
# Runs every time the subscription-service container starts.
set -e   # stop at the first failing command (e.g. DB unreachable -> container exits, Docker restarts it)

echo "==> Applying database migrations (alembic upgrade head)"
alembic upgrade head

echo "==> Seeding plans (existing ones are skipped)"
python -m app.seed

echo "==> Starting API on :8001"
# exec: uvicorn REPLACES this shell as process 1, so it receives Docker's stop signal (SIGTERM)
# directly and can shut down cleanly (stop scheduler, flush Kafka producer).
exec uvicorn app.main:app --host 0.0.0.0 --port 8001
