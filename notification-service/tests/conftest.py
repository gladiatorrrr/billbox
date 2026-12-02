"""
conftest.py — shared test setup for notification-service.

No Kafka, no SMTP server needed:
  - Redis    -> fakeredis (an in-memory Redis, incl. Lua scripts). With TEST_REAL_REDIS=1 the
                dedup tests ALSO run against a real Redis (database 15, emptied before/after).
  - Kafka    -> FakeMessage (what consumer.poll() would return) and FakeProducer (for the DLQ)
  - Email    -> handle_message's send_with_retry is replaced by a fake that records calls
"""

import json
import os
from datetime import date, timedelta

import fakeredis
import pytest
import redis

from app import consumer, dedup
from app.config import settings
from app.email_sender import EmailSendError


def _use_redis(monkeypatch, client):
    """Point dedup.py at this Redis client (and re-register the Lua release script on it)."""
    monkeypatch.setattr(dedup, "_redis", client)
    monkeypatch.setattr(dedup, "_RELEASE_IF_OWNER", client.register_script(dedup._RELEASE_IF_OWNER.script))


@pytest.fixture
def fake_redis(monkeypatch):
    client = fakeredis.FakeRedis(decode_responses=True)
    _use_redis(monkeypatch, client)
    return client


@pytest.fixture(params=["fakeredis", "real-redis"])
def any_redis(request, monkeypatch):
    """Runs a test twice: once on fakeredis, once on a real Redis (only if TEST_REAL_REDIS=1)."""
    if request.param == "fakeredis":
        client = fakeredis.FakeRedis(decode_responses=True)
    else:
        if not os.environ.get("TEST_REAL_REDIS"):
            pytest.skip("set TEST_REAL_REDIS=1 to also test against a real Redis")
        client = redis.Redis(
            host=settings.redis_host, port=settings.redis_port, password=settings.redis_password or None,
            db=15, decode_responses=True,
        )
        client.flushdb()
    _use_redis(monkeypatch, client)
    yield client
    if request.param == "real-redis":
        client.flushdb()


# ---------------------------------------------------------------------------
# Kafka stand-ins
# ---------------------------------------------------------------------------
class FakeMessage:
    """Looks like a confluent_kafka.Message to handle_message()."""

    def __init__(self, value, topic=None, key=b"1", partition=0, offset=0):
        self._value = value if isinstance(value, bytes) else json.dumps(value).encode()
        self._topic = topic or settings.reminder_topic
        self._key, self._partition, self._offset = key, partition, offset

    def value(self):
        return self._value

    def topic(self):
        return self._topic

    def key(self):
        return self._key

    def partition(self):
        return self._partition

    def offset(self):
        return self._offset


class FakeProducer:
    """Records DLQ messages. fail=True simulates Kafka refusing the DLQ write."""

    def __init__(self, fail=False):
        self.messages, self.fail, self._callbacks = [], fail, []

    def produce(self, topic, key, value, headers, on_delivery):
        self.messages.append({"topic": topic, "key": key, "value": value, "headers": dict(headers)})
        self._callbacks.append(on_delivery)

    def flush(self, timeout=None):
        for callback in self._callbacks:
            callback("broker unavailable" if self.fail else None, None)
        self._callbacks = []
        return 0


@pytest.fixture
def dlq():
    return FakeProducer()


# ---------------------------------------------------------------------------
# Fake email sender
# ---------------------------------------------------------------------------
class FakeSender:
    def __init__(self):
        self.sent, self.fail = [], False

    def __call__(self, to, subject, text, html):
        if self.fail:
            raise EmailSendError("ConnectionRefusedError: [Errno 111] Connection refused (after 4 attempts)")
        self.sent.append({"to": to, "subject": subject, "text": text, "html": html})
        return 1  # attempts used


@pytest.fixture
def sender(monkeypatch):
    fake = FakeSender()
    monkeypatch.setattr(consumer, "send_with_retry", fake)
    return fake


# ---------------------------------------------------------------------------
# Example events (same shape subscription-service publishes)
# ---------------------------------------------------------------------------
RENEWAL = (date.today() + timedelta(days=7)).isoformat()


@pytest.fixture
def reminder_event():
    return {
        "event_id": f"1-{RENEWAL}-7", "event_type": "RENEWAL_REMINDER", "subscription_id": 1, "user_id": 1,
        "user_email": "asha@example.com", "user_name": "Asha", "plan_name": "Premium", "price_inr": 799,
        "renewal_date": RENEWAL, "days_before": 7, "days_left": 7, "created_at": "2026-12-02T09:00:00+05:30",
        "confirm_url": "http://localhost:8001/actions/confirm?token=abc",
        "cancel_url": "http://localhost:8001/actions/cancel?token=def",
    }


@pytest.fixture
def payment_event():
    return {
        "event_id": "renewal-1-2026-12-09", "event_type": "PAYMENT_SUCCEEDED", "payment_id": 7, "subscription_id": 1,
        "user_id": 1, "user_email": "asha@example.com", "user_name": "Asha", "plan_name": "Premium",
        "amount_inr": 799, "period_start": "2026-12-09", "period_end": "2027-01-07",
        "next_renewal_date": "2027-01-08", "created_at": "2026-12-09T00:30:00+05:30",
    }


@pytest.fixture
def ended_event():
    return {
        "event_id": "ended-1-2026-12-09", "event_type": "SUBSCRIPTION_ENDED", "subscription_id": 1, "user_id": 1,
        "user_email": "asha@example.com", "user_name": "Asha", "plan_name": "Premium", "reason": "cancelled",
        "ended_on": "2026-12-09", "created_at": "2026-12-09T00:30:00+05:30",
    }
