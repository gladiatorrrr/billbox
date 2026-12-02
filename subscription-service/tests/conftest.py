"""
conftest.py — shared test setup. pytest loads this automatically before any test.

What it provides:
  - A SEPARATE database "billbox_test" (never your real "billbox" data), created if missing
    and migrated with the real Alembic migrations (so migrations are tested too).
  - Before EVERY test: all tables emptied and the 3 plans re-seeded -> tests can't affect each other.
  - Fixtures (things a test asks for by naming them as an argument):
        client         -> FastAPI TestClient (calls the API in-process, no server needed)
        db             -> a SQLAlchemy session
        fake_producer  -> replaces Kafka: records published events instead of sending them
        make_user / make_sub -> quick ways to create test data
"""

import os

# These MUST be set before "app" is imported, because app/config.py reads them at import time.
os.environ["POSTGRES_DB"] = os.environ.get("TEST_POSTGRES_DB", "billbox_test")
os.environ.setdefault("TOKEN_SECRET", "test-secret-not-for-production")
os.environ["NO_REPLY_POLICY"] = "expire"
os.environ["APP_ENV"] = "dev"

from datetime import timedelta  # noqa: E402
from pathlib import Path  # noqa: E402

import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import kafka_producer  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Subscription, SubscriptionStatus, User  # noqa: E402
from app.seed import main as seed_plans  # noqa: E402
from app.timeutils import now_local, today_local  # noqa: E402

SERVICE_DIR = Path(__file__).resolve().parents[1]

# Plan ids after seeding (seed order): 1 Basic ₹199, 2 Standard ₹499, 3 Premium ₹799
BASIC, STANDARD, PREMIUM = 1, 2, 3


def _create_test_database() -> None:
    """CREATE DATABASE billbox_test if it doesn't exist (connects to the built-in 'postgres' DB)."""
    with psycopg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password,
        dbname="postgres",
        autocommit=True,  # CREATE DATABASE can't run inside a transaction
    ) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (settings.postgres_db,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{settings.postgres_db}"')


@pytest.fixture(scope="session", autouse=True)
def database():
    """Once per test run: make sure the test DB exists and is fully migrated."""
    if settings.postgres_db == "billbox":
        pytest.exit("Refusing to run tests against the real 'billbox' database.")
    _create_test_database()
    alembic_cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    command.upgrade(alembic_cfg, "head")
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables(database):
    """Before each test: empty every table, reset ids to 1, seed the 3 plans."""
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE payments, subscriptions, users, plans RESTART IDENTITY CASCADE"))
    seed_plans()
    yield


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client():
    # Not used as `with TestClient(app)`, so the lifespan (Kafka producer + scheduler) does NOT start.
    return TestClient(app)


# ---------------------------------------------------------------------------
# Fake Kafka producer
# ---------------------------------------------------------------------------
class FakeProducer:
    """Stands in for app.kafka_producer: publish() queues, flush() 'delivers' and runs callbacks.

    fail_ids: event ids that should be reported as failed (to test retry behaviour).
    """

    def __init__(self):
        self.sent: list[dict] = []
        self._pending: list[tuple] = []
        self.fail_ids: set[str] = set()

    def publish(self, topic, key, event, on_result=None):
        self._pending.append((topic, key, event, on_result))

    def flush(self, timeout: float = 10.0) -> int:
        for topic, key, event, on_result in self._pending:
            ok = event["event_id"] not in self.fail_ids
            if ok:
                self.sent.append({"topic": topic, "key": key, "event": event})
            if on_result:
                on_result(event["event_id"], ok)
        self._pending = []
        return 0

    def event_ids(self) -> list[str]:
        return [m["event"]["event_id"] for m in self.sent]


@pytest.fixture
def fake_producer(monkeypatch):
    fake = FakeProducer()
    monkeypatch.setattr(kafka_producer, "publish", fake.publish)
    monkeypatch.setattr(kafka_producer, "flush", fake.flush)
    return fake


# ---------------------------------------------------------------------------
# Test data factories
# ---------------------------------------------------------------------------
@pytest.fixture
def make_user(db):
    counter = {"n": 0}

    def _make(name: str | None = None, email: str | None = None) -> User:
        counter["n"] += 1
        user = User(name=name or f"User {counter['n']}", email=email or f"user{counter['n']}@example.com")
        db.add(user)
        db.commit()
        return user

    return _make


@pytest.fixture
def make_sub(db, make_user):
    """make_sub(days=7, status=..., plan_id=..., reminded_days_ago=None) -> Subscription

    days               renewal_date = today + days (negative = in the past)
    reminded_days_ago  sets last_reminder_sent_at to that many days ago (None = never)
    """

    def _make(days=30, status=SubscriptionStatus.ACTIVE, plan_id=PREMIUM, user=None, reminded_days_ago=None):
        user = user or make_user()
        sub = Subscription(
            user_id=user.id,
            plan_id=plan_id,
            start_date=today_local() + timedelta(days=days - 30),
            renewal_date=today_local() + timedelta(days=days),
            status=status,
            last_reminder_sent_at=(
                None if reminded_days_ago is None else now_local() - timedelta(days=reminded_days_ago)
            ),
        )
        db.add(sub)
        db.commit()
        return sub

    return _make
