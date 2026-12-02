"""Redis dedup tests: lock -> sent, duplicates, release on failure, TTLs."""

from app import dedup
from app.config import settings

KEY = "notified:1-2026-12-09-7"


def test_new_event_gets_a_processing_lock(any_redis):
    token = dedup.acquire("1-2026-12-09-7")
    assert token.startswith("processing:")
    assert any_redis.get(KEY) == token
    assert 0 < any_redis.ttl(KEY) <= settings.lock_ttl_seconds   # lock expires by itself


def test_mark_sent_makes_later_acquire_a_duplicate(any_redis):
    dedup.acquire("1-2026-12-09-7")
    dedup.mark_sent("1-2026-12-09-7")
    assert any_redis.get(KEY) == "sent"
    assert any_redis.ttl(KEY) > 29 * 24 * 3600                    # remembered ~30 days
    assert dedup.acquire("1-2026-12-09-7") is None                # duplicate


def test_release_after_failure_allows_a_retry(any_redis):
    token = dedup.acquire("1-2026-12-09-7")
    dedup.release("1-2026-12-09-7", token)
    assert any_redis.get(KEY) is None
    assert dedup.acquire("1-2026-12-09-7") is not None            # can be tried again


def test_release_only_deletes_our_own_lock(any_redis):
    any_redis.set(KEY, "processing:someone-else")
    dedup.release("1-2026-12-09-7", "processing:my-old-token")
    assert any_redis.get(KEY) == "processing:someone-else"


def test_release_never_deletes_sent(any_redis):
    token = dedup.acquire("1-2026-12-09-7")
    dedup.mark_sent("1-2026-12-09-7")
    dedup.release("1-2026-12-09-7", token)
    assert any_redis.get(KEY) == "sent"


def test_waits_while_another_worker_is_sending(fake_redis, monkeypatch):
    """Another worker holds the lock; when it finishes ('sent'), acquire reports a duplicate."""
    fake_redis.set(KEY, "processing:other-worker")
    waits = []

    def fake_sleep(seconds):
        waits.append(seconds)
        fake_redis.set(KEY, "sent")  # the other worker finishes while we wait

    monkeypatch.setattr(dedup.time, "sleep", fake_sleep)
    assert dedup.acquire("1-2026-12-09-7") is None
    assert waits == [1]
