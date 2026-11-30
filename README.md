# BillBox

Event-driven subscription management platform.

| Folder | What it is |
|---|---|
| `subscription-service/` | FastAPI + SQLAlchemy + PostgreSQL. Users, plans, subscriptions REST API on port 8001 (Kafka publishing comes later). |
| `notification-service/` | Kafka consumer. Uses Redis to skip duplicate events, sends reminder emails (not built yet). |
| `frontend/` | React dashboard (later). |
| `scripts/check_infra.py` | Checks that Postgres, Redis and Kafka are reachable. |

## Quick start

```bash
cp .env.example .env                 # then edit the passwords
docker compose up -d                 # start Postgres, Kafka, Redis
docker compose ps                    # wait until all show "healthy"

python3 -m venv .venv && source .venv/bin/activate
pip install -r scripts/requirements.txt
python scripts/check_infra.py        # prints OK/FAIL for each

docker compose down                  # stop (data is kept)
docker compose down -v               # stop AND delete all data
```

Kafka is reachable from your laptop at `localhost:9092`, and from other containers at `kafka:29092`.
