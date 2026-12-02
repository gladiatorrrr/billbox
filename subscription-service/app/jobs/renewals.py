"""
renewals.py — the daily renewal-day job (Step 6).

Runs at 00:30 Asia/Kolkata (scheduler.py) and on POST /admin/run-renewals.
Like the reminder job, it only needs a DB session, no HTTP.

For every subscription whose renewal_date is TODAY OR EARLIER and isn't EXPIRED yet:

    status          what happens                                       event published
    ─────────────   ────────────────────────────────────────────────   ──────────────────────────────
    CONFIRMED       payment SUCCESS, renewal_date += cycle, -> ACTIVE   PAYMENT_SUCCEEDED
    CANCELLED       -> EXPIRED                                          SUBSCRIPTION_ENDED (cancelled)
    ACTIVE /        NO_REPLY_POLICY=expire (default) -> EXPIRED         SUBSCRIPTION_ENDED (no_reply)
    REMINDER_SENT   NO_REPLY_POLICY=renew  -> same as CONFIRMED         PAYMENT_SUCCEEDED

Why "<= today" and not "== today": if the job doesn't run one night (app down),
yesterday's renewals are still found and handled tonight instead of being skipped forever.

Safe to run twice (idempotent), three layers:
  1. After renewing, renewal_date is in the future and after expiring, status is EXPIRED,
     so a second run simply doesn't find them.
  2. Each subscription is LOCKED (SELECT ... FOR UPDATE) and re-checked before changing it,
     so two runs at the same moment can't both process it.
  3. The database's unique constraint on payments(subscription_id, period_start) refuses
     a second payment for the same period no matter what.
And event_ids are built from business data ("renewal-5-2026-12-09"), so if an event
is ever published twice, notification-service's Redis dedup still sends one email.

Order: we COMMIT first, then publish. For money, the database is the truth: we never
want an email saying "payment received" for a payment that didn't get saved.
(The opposite risk — saved but the event failed — means a missing receipt email,
which is logged. A later step could fix that with an "outbox" table.)
"""

import logging
import threading
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import kafka_producer
from app.config import settings
from app.models import Payment, PaymentStatus, Subscription, SubscriptionStatus
from app.timeutils import now_local, today_local

logger = logging.getLogger(__name__)

# Everything except EXPIRED still needs renewal-day processing.
PROCESSABLE_STATUSES = (
    SubscriptionStatus.CONFIRMED,
    SubscriptionStatus.CANCELLED,
    SubscriptionStatus.ACTIVE,
    SubscriptionStatus.REMINDER_SENT,
)
NO_REPLY_STATUSES = (SubscriptionStatus.ACTIVE, SubscriptionStatus.REMINDER_SENT)

RENEW = "RENEWED"
EXPIRE = "EXPIRED"
SKIP = "SKIPPED"

_run_lock = threading.Lock()


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------
def decide(sub: Subscription) -> tuple[str, str | None]:
    """Return (RENEW or EXPIRE, end reason or None) for a subscription on its renewal day."""
    if sub.status == SubscriptionStatus.CONFIRMED:
        return RENEW, None
    if sub.status == SubscriptionStatus.CANCELLED:
        return EXPIRE, "cancelled"
    # ACTIVE / REMINDER_SENT: the user never answered
    if settings.no_reply_policy == "renew":
        return RENEW, None
    return EXPIRE, "no_reply"


# ---------------------------------------------------------------------------
# The two actions (they change the objects; the caller commits)
# ---------------------------------------------------------------------------
def renew(db: Session, sub: Subscription) -> dict:
    """Simulated payment + move to the next billing period. Returns the event to publish."""
    period_start = sub.renewal_date
    next_renewal = period_start + timedelta(days=sub.plan.billing_cycle_days)

    payment = Payment(
        subscription_id=sub.id,
        user_id=sub.user_id,
        amount_inr=sub.plan.price_inr,      # the CURRENT plan's price (plan changes apply from here)
        status=PaymentStatus.SUCCESS,       # simulated: no real payment gateway yet
        period_start=period_start,
        period_end=next_renewal - timedelta(days=1),   # inclusive: 09 Dec .. 07 Jan
    )
    db.add(payment)

    sub.renewal_date = next_renewal
    sub.status = SubscriptionStatus.ACTIVE      # waiting for next cycle's answer again
    sub.last_reminder_sent_at = None            # next cycle's reminders start fresh

    # flush = send the INSERT/UPDATE now (still inside the transaction, not committed).
    # Gives us payment.id, and if the unique constraint is violated we find out here.
    db.flush()

    return {
        "event_id": f"renewal-{sub.id}-{period_start.isoformat()}",   # one per subscription per period
        "event_type": "PAYMENT_SUCCEEDED",
        "payment_id": payment.id,
        "subscription_id": sub.id,
        "user_id": sub.user_id,
        "user_email": sub.user.email,
        "user_name": sub.user.name,
        "plan_name": sub.plan.name,
        "amount_inr": payment.amount_inr,
        "period_start": payment.period_start.isoformat(),
        "period_end": payment.period_end.isoformat(),
        "next_renewal_date": next_renewal.isoformat(),
        "created_at": now_local().isoformat(),
    }


def expire(sub: Subscription, reason: str) -> dict:
    """End the subscription. Returns the event to publish."""
    ended_on = sub.renewal_date
    sub.status = SubscriptionStatus.EXPIRED
    return {
        "event_id": f"ended-{sub.id}-{ended_on.isoformat()}",
        "event_type": "SUBSCRIPTION_ENDED",
        "subscription_id": sub.id,
        "user_id": sub.user_id,
        "user_email": sub.user.email,
        "user_name": sub.user.name,
        "plan_name": sub.plan.name,
        "reason": reason,                     # "cancelled" or "no_reply"
        "ended_on": ended_on.isoformat(),
        "created_at": now_local().isoformat(),
    }


# ---------------------------------------------------------------------------
# Finding and locking
# ---------------------------------------------------------------------------
def find_due_ids(db: Session, today: date) -> list[int]:
    """IDs of subscriptions whose renewal day is today or already passed."""
    query = (
        select(Subscription.id)
        .where(Subscription.renewal_date <= today, Subscription.status.in_(PROCESSABLE_STATUSES))
        .order_by(Subscription.id)
    )
    return list(db.scalars(query).all())


def lock_subscription(db: Session, subscription_id: int) -> Subscription | None:
    """Load one subscription with a row lock (SELECT ... FOR UPDATE).

    While we hold the lock, any other transaction trying to lock the same row WAITS
    until we commit. populate_existing=True -> always read fresh values from the DB.
    """
    query = (
        select(Subscription)
        .where(Subscription.id == subscription_id)
        .options(selectinload(Subscription.user), selectinload(Subscription.plan))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return db.scalar(query)


# ---------------------------------------------------------------------------
# The job
# ---------------------------------------------------------------------------
def run_renewals(db: Session) -> dict:
    """Process every due subscription. Returns a summary dict."""
    with _run_lock:
        today = today_local()
        due_ids = find_due_ids(db, today)
        logger.info("Renewal job for %s: %d subscription(s) due (no-reply policy: %s)",
                    today, len(due_ids), settings.no_reply_policy)

        actions = []
        delivered: set[str] = set()

        def on_result(event_id: str, ok: bool) -> None:
            if ok:
                delivered.add(event_id)

        for sub_id in due_ids:
            sub = lock_subscription(db, sub_id)

            # Re-check AFTER locking: another run may have handled it while we waited.
            if sub is None or sub.renewal_date > today or sub.status not in PROCESSABLE_STATUSES:
                db.rollback()   # releases the lock
                actions.append({"subscription_id": sub_id, "action": SKIP, "event_id": None})
                continue

            action, reason = decide(sub)
            try:
                event = renew(db, sub) if action == RENEW else expire(sub, reason)
                db.commit()     # one subscription = one transaction (payment + status change together)
            except IntegrityError:
                # The unique constraint fired: this period was already paid. Undo and move on.
                db.rollback()
                logger.warning("Subscription %d: payment for this period already exists, skipping", sub_id)
                actions.append({"subscription_id": sub_id, "action": SKIP, "event_id": None})
                continue

            # Saved -> now tell the world. key = user_id (same partition rule as reminders).
            kafka_producer.publish(settings.billing_topic, key=str(sub.user_id), event=event, on_result=on_result)
            actions.append({"subscription_id": sub_id, "action": action, "event_id": event["event_id"]})
            logger.info("Subscription %d -> %s (%s)", sub_id, action, event["event_id"])

        kafka_producer.flush()
        event_ids = [a["event_id"] for a in actions if a["event_id"]]
        failed = [e for e in event_ids if e not in delivered]
        for event_id in failed:
            logger.error("Billing event %s was saved in the DB but NOT delivered to Kafka", event_id)

        summary = {
            "run_date": today.isoformat(),
            "due": len(due_ids),
            "renewed": sum(a["action"] == RENEW for a in actions),
            "expired": sum(a["action"] == EXPIRE for a in actions),
            "skipped": sum(a["action"] == SKIP for a in actions),
            "events_published": len(event_ids) - len(failed),
            "events_failed": len(failed),
            "actions": actions,
        }
        logger.info("Renewal job finished: renewed=%d expired=%d skipped=%d",
                    summary["renewed"], summary["expired"], summary["skipped"])
        return summary
