"""
dedup.py — make sure each event_id is emailed at most once, using Redis.

Why do we need this? Kafka guarantees "at least once" delivery: a message can arrive
TWICE (after a crash before commit, after a rebalance, or because the producer
published the same reminder again). Without this file, the user would get two emails.

One Redis key per event:  notified:<event_id>      e.g. notified:1-2026-12-08-7
It can hold two kinds of values:
    "processing:<token>"  -> a worker is sending this email RIGHT NOW (short lock, 120 s)
    "sent"                -> the email was sent (kept 30 days)
    (no key)              -> never handled, or a previous attempt failed

The flow used by consumer.py:
    1. acquire(event_id)
         SET key "processing:<token>" NX EX 120     (NX = only if the key doesn't exist)
         - worked          -> we own it, go send            -> returns token
         - key is "sent"   -> duplicate, skip               -> returns None
         - key is "processing:..." -> another worker is sending it; wait and check again
    2a. send succeeded -> mark_sent(event_id)       key = "sent", TTL 30 days
    2b. send failed    -> release(event_id, token)  delete the lock, so a later retry is possible

Why the token? If our lock expired (we were very slow) and another worker took it,
release() must not delete THEIR lock. So we only delete it if it still holds OUR token.

Useful commands to look inside Redis yourself:
    docker exec -it billbox-redis redis-cli -a <REDIS_PASSWORD>
    > KEYS notified:*                 (list our keys — fine locally, avoid on big production Redis)
    > GET notified:1-2026-12-08-7     ("sent" or "processing:...")
    > TTL notified:1-2026-12-08-7     (seconds until Redis deletes it)
"""

import logging
import time
import uuid  # makes random unique ids for our lock tokens

import redis

from app.config import settings

logger = logging.getLogger(__name__)

SENT = "sent"
PROCESSING_PREFIX = "processing:"

# One Redis client for the whole service. It keeps a small pool of connections
# and reconnects by itself if the connection drops.
#   password=... or None     -> "" in .env means "no password"
#   decode_responses=True    -> Redis gives us str ("sent") instead of bytes (b"sent")
#   socket_timeout=5         -> don't hang forever if Redis stops answering
_redis = redis.Redis(
    host=settings.redis_host,
    port=settings.redis_port,
    password=settings.redis_password or None,
    db=settings.redis_db,
    decode_responses=True,
    socket_timeout=5,
)

# "Delete the key only if its value is still our token" must be ONE atomic step,
# otherwise someone could change the key between our GET and our DEL.
# Redis runs a Lua script atomically, so we use a tiny one.
#   KEYS[1] = the key name, ARGV[1] = our token
#   returns 1 if it deleted the key, 0 if the key held something else (not ours)
_RELEASE_IF_OWNER = _redis.register_script(
    """
    if redis.call('GET', KEYS[1]) == ARGV[1] then
        return redis.call('DEL', KEYS[1])
    end
    return 0
    """
)


def _key(event_id: str) -> str:
    """event id -> Redis key name. The "notified:" prefix groups our keys together."""
    return f"notified:{event_id}"


def check_connection() -> None:
    """Fail fast at startup if Redis is unreachable or the password is wrong."""
    _redis.ping()  # raises an exception if Redis doesn't answer "PONG"


def acquire(event_id: str) -> str | None:
    """Try to become the one worker that sends this event.

    Returns a token (str) if we should send, or None if it was already sent.
    """
    key = _key(event_id)
    # A random value only WE know, e.g. "processing:3f9a1c...". Used later by release().
    token = PROCESSING_PREFIX + uuid.uuid4().hex

    while True:
        # SET key token NX EX 120 — in ONE atomic command:
        #   nx=True -> only set it if the key doesn't exist (so only one worker can win)
        #   ex=120  -> Redis auto-deletes it after 120 s (if we crash, the lock frees itself)
        # Returns True if we set it, None if the key already existed.
        if _redis.set(key, token, nx=True, ex=settings.lock_ttl_seconds):
            return token

        # Someone already has this key. What's in it?
        value = _redis.get(key)
        if value == SENT:
            return None  # already emailed -> caller treats it as a duplicate
        if value is None:
            continue  # the lock disappeared between our SET and GET -> just try again

        # It's "processing:..." -> someone else is sending it right now. Usually it finishes
        # in seconds. If that worker crashed, the lock expires by itself after lock_ttl_seconds.
        # (Rare: same-user events go to one partition = one worker, so this mostly
        # happens during a rebalance.)
        logger.info("Event %s is being processed by another worker, waiting...", event_id)
        time.sleep(1)


def mark_sent(event_id: str) -> None:
    """Email was sent: remember it for dedup_ttl_days (replaces the processing lock)."""
    # Plain SET overwrites the "processing:<token>" value with "sent" and a 30-day expiry.
    # After 30 days Redis deletes it automatically, so Redis doesn't fill up forever.
    _redis.set(_key(event_id), SENT, ex=settings.dedup_ttl_days * 24 * 3600)


def release(event_id: str, token: str) -> None:
    """Sending failed: remove OUR lock so the event can be retried later (e.g. replayed from the DLQ)."""
    _RELEASE_IF_OWNER(keys=[_key(event_id)], args=[token])
