"""
renewal_reminders.py — the daily "your subscription renews soon" job.

run_renewal_reminders(db) knows nothing about HTTP or the scheduler. It just needs
a database session. That's why both callers can use it:
    - app/scheduler.py        -> every day at 09:00 Asia/Kolkata
    - POST /admin/run-reminders -> right now, for testing

What it does:
    1. Find subscriptions renewing in the next 1-7 days whose CURRENT reminder tier hasn't been sent
    2. Publish one RENEWAL_REMINDER event per subscription to Kafka
    3. Wait for Kafka to confirm (flush)
    4. Mark the confirmed ones REMINDER_SENT + last_reminder_sent_at, then commit

Reminder tiers (Step 6 change):
    Before, we only matched EXACTLY 7, 3 or 1 days away, so if the job didn't run on
    the 7-days-before day (app down), that reminder was lost forever.
    Now we ask "which tier SHOULD have been sent by now?" and send it if it wasn't:

        days left:   8   7   6   5   4   3   2   1   0
        tier:        -   7   7   7   7   3   3   1   -     (- = no reminder)

    So with 6 days left and nothing sent yet, the 7-day reminder goes out now (late but not lost).
    The event_id still uses the TIER ("...-7"), so it's the same id whichever day it's sent.
"""

import logging
import threading
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import kafka_producer
from app.config import settings
from app.models import Subscription, SubscriptionStatus
from app.timeutils import TZ, now_local, today_local
from app.tokens import make_token

logger = logging.getLogger(__name__)

# Remind this many days before the renewal date (largest first).
REMINDER_TIERS = (7, 3, 1)

# Only these statuses get reminders. (CONFIRMED users already said "continue";
# CANCELLED / EXPIRED subscriptions are finished.)
REMINDABLE_STATUSES = (SubscriptionStatus.ACTIVE, SubscriptionStatus.REMINDER_SENT)

# If the scheduler and the admin endpoint fire at the same moment, make the
# second one wait. When it runs, the "tier already sent" rule finds nothing to do.
_run_lock = threading.Lock()


def tier_for(days_left: int) -> int | None:
    """Which reminder tier applies with this many days left? (see the table above)

    tier_for(6) -> 7,  tier_for(3) -> 3,  tier_for(2) -> 3,  tier_for(1) -> 1,
    tier_for(8) -> None (too early),  tier_for(0) -> None (renewal day: no reminder)
    """
    if days_left < 1:
        return None
    reached = [tier for tier in REMINDER_TIERS if days_left <= tier]
    return min(reached) if reached else None


def due_tier(sub: Subscription) -> int | None:
    """The tier to send for this subscription today, or None if nothing is due."""
    today = today_local()
    tier_now = tier_for((sub.renewal_date - today).days)
    if tier_now is None:
        return None
    if sub.last_reminder_sent_at is None:
        return tier_now  # never reminded for this renewal

    # Which tier was the LAST reminder? Work it out from the day it was sent (India time).
    sent_day = sub.last_reminder_sent_at.astimezone(TZ).date()
    tier_then = tier_for((sub.renewal_date - sent_day).days)

    # Same tier -> already sent (this also covers "already sent today").
    # Different (an earlier, bigger tier, or none) -> this tier is still owed.
    return None if tier_then == tier_now else tier_now


def action_url(sub: Subscription, action: str) -> str:
    """Signed link for the email, e.g. http://localhost:8001/actions/confirm?token=eyJ..."""
    token = make_token(sub.id, action, sub.renewal_date)
    return f"{settings.public_base_url}/actions/{action}?token={token}"  # tokens are already URL-safe


def build_event(sub: Subscription, tier: int) -> dict:
    """Turn a subscription into the JSON event we publish."""
    return {
        # Same subscription + same renewal + same tier => same id, always (even if sent late).
        # The notification-service stores seen ids in Redis to skip duplicates.
        "event_id": f"{sub.id}-{sub.renewal_date.isoformat()}-{tier}",
        "event_type": "RENEWAL_REMINDER",
        "subscription_id": sub.id,
        "user_id": sub.user_id,
        "user_email": sub.user.email,
        "user_name": sub.user.name,
        "plan_name": sub.plan.name,
        "price_inr": sub.plan.price_inr,
        "renewal_date": sub.renewal_date.isoformat(),  # "YYYY-MM-DD"
        "days_before": tier,                                    # the tier (7 / 3 / 1), part of the id
        "days_left": (sub.renewal_date - today_local()).days,   # the real number, for the email text
        "created_at": now_local().isoformat(),
        # Ready-made signed links. notification-service only puts them in the email,
        # so it never needs TOKEN_SECRET.
        "confirm_url": action_url(sub, "confirm"),
        "cancel_url": action_url(sub, "cancel"),
    }


def find_due_subscriptions(db: Session) -> list[tuple[Subscription, int]]:
    """(subscription, tier) pairs that need a reminder today."""
    today = today_local()

    query = (
        select(Subscription)
        # selectinload: fetch all needed users and plans in 2 extra queries in total,
        # instead of 2 queries PER subscription (the "N+1 problem").
        .options(selectinload(Subscription.user), selectinload(Subscription.plan))
        .where(
            Subscription.status.in_(REMINDABLE_STATUSES),
            # Renewing in the next 1..7 days (the reminder window)
            Subscription.renewal_date >= today + timedelta(days=1),
            Subscription.renewal_date <= today + timedelta(days=max(REMINDER_TIERS)),
        )
        .order_by(Subscription.id)
    )
    candidates = db.scalars(query).all()

    # The tier rule is easier to read in Python than in SQL, and there are few candidates.
    due = []
    for sub in candidates:
        tier = due_tier(sub)
        if tier is not None:
            due.append((sub, tier))
    return due


def run_renewal_reminders(db: Session) -> dict:
    """Publish today's reminders. Returns a summary dict."""
    with _run_lock:
        today = today_local()
        due = find_due_subscriptions(db)
        logger.info("Reminder job for %s: %d subscription(s) due", today, len(due))

        # 1) Queue one event per subscription.
        event_ids: dict[int, str] = {}   # subscription id -> event id
        delivered: set[str] = set()      # event ids Kafka confirmed

        def on_result(event_id: str, ok: bool) -> None:
            if ok:
                delivered.add(event_id)

        for sub, tier in due:
            event = build_event(sub, tier)
            event_ids[sub.id] = event["event_id"]
            # key = user_id -> all of one user's events land on the same partition (stay in order)
            kafka_producer.publish(settings.reminder_topic, key=str(sub.user_id), event=event, on_result=on_result)

        # 2) Wait for Kafka to confirm. Delivery callbacks (on_result) run inside flush().
        not_answered = kafka_producer.flush()

        # 3) Only mark subscriptions whose event Kafka actually confirmed.
        #    Failed ones stay unmarked, so the next run retries them (and the tier rule
        #    means "next run" can be tomorrow too — the reminder is late, not lost).
        sent_at = now_local()
        published = []
        for sub, _tier in due:
            if event_ids[sub.id] in delivered:
                sub.status = SubscriptionStatus.REMINDER_SENT
                sub.last_reminder_sent_at = sent_at
                published.append(event_ids[sub.id])

        # 4) Save to PostgreSQL.
        db.commit()

        summary = {
            "run_date": today.isoformat(),
            "due": len(due),
            "published": len(published),
            "failed": len(due) - len(published),
            "not_answered_by_kafka": not_answered,
            "event_ids": published,
        }
        logger.info("Reminder job finished: %s", summary)
        return summary
