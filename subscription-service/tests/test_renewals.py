"""Renewal job tests: confirmed / cancelled / no-reply paths and idempotency."""

from datetime import timedelta

from conftest import STANDARD
from sqlalchemy import func, select

from app.config import settings
from app.jobs.renewals import run_renewals
from app.models import Payment, PaymentStatus, Subscription, SubscriptionStatus


def payment_count(db) -> int:
    return db.scalar(select(func.count()).select_from(Payment))


def test_confirmed_is_charged_and_renewed(db, fake_producer, make_sub):
    sub = make_sub(days=0, status=SubscriptionStatus.CONFIRMED, plan_id=STANDARD, reminded_days_ago=1)
    old_renewal = sub.renewal_date

    summary = run_renewals(db)
    assert (summary["renewed"], summary["expired"]) == (1, 0)

    db.refresh(sub)
    assert sub.status == SubscriptionStatus.ACTIVE
    assert sub.renewal_date == old_renewal + timedelta(days=30)
    assert sub.last_reminder_sent_at is None

    payment = db.scalar(select(Payment))
    assert (payment.amount_inr, payment.status) == (499, PaymentStatus.SUCCESS)
    assert payment.period_start == old_renewal
    assert payment.period_end == old_renewal + timedelta(days=29)   # inclusive

    message = fake_producer.sent[0]
    assert message["topic"] == settings.billing_topic
    assert message["key"] == str(sub.user_id)
    event = message["event"]
    assert event["event_type"] == "PAYMENT_SUCCEEDED"
    assert event["event_id"] == f"renewal-{sub.id}-{old_renewal.isoformat()}"
    assert event["next_renewal_date"] == sub.renewal_date.isoformat()


def test_cancelled_is_expired(db, fake_producer, make_sub):
    sub = make_sub(days=0, status=SubscriptionStatus.CANCELLED)
    assert run_renewals(db)["expired"] == 1
    db.refresh(sub)
    assert sub.status == SubscriptionStatus.EXPIRED
    event = fake_producer.sent[0]["event"]
    assert (event["event_type"], event["reason"]) == ("SUBSCRIPTION_ENDED", "cancelled")
    assert payment_count(db) == 0


def test_no_reply_expires_by_default(db, fake_producer, make_sub):
    sub = make_sub(days=0, status=SubscriptionStatus.REMINDER_SENT)
    run_renewals(db)
    db.refresh(sub)
    assert sub.status == SubscriptionStatus.EXPIRED
    assert fake_producer.sent[0]["event"]["reason"] == "no_reply"
    assert payment_count(db) == 0


def test_no_reply_renews_with_renew_policy(db, fake_producer, make_sub, monkeypatch):
    monkeypatch.setattr(settings, "no_reply_policy", "renew")
    sub = make_sub(days=0, status=SubscriptionStatus.ACTIVE)
    assert run_renewals(db)["renewed"] == 1
    db.refresh(sub)
    assert sub.status == SubscriptionStatus.ACTIVE
    assert payment_count(db) == 1
    assert fake_producer.sent[0]["event"]["event_type"] == "PAYMENT_SUCCEEDED"


def test_overdue_renewal_is_caught_up(db, fake_producer, make_sub):
    sub = make_sub(days=-2, status=SubscriptionStatus.CONFIRMED)  # job missed 2 nights
    old_renewal = sub.renewal_date
    assert run_renewals(db)["renewed"] == 1
    assert db.scalar(select(Payment)).period_start == old_renewal


def test_future_and_expired_are_untouched(db, fake_producer, make_sub):
    make_sub(days=1, status=SubscriptionStatus.CONFIRMED)
    make_sub(days=0, status=SubscriptionStatus.EXPIRED)
    summary = run_renewals(db)
    assert summary["due"] == 0
    assert fake_producer.sent == []


def test_rerun_same_day_creates_no_duplicate_payment(db, fake_producer, make_sub):
    make_sub(days=0, status=SubscriptionStatus.CONFIRMED)
    make_sub(days=0, status=SubscriptionStatus.CANCELLED)
    run_renewals(db)
    second = run_renewals(db)
    assert (second["due"], second["renewed"], second["expired"]) == (0, 0, 0)
    assert payment_count(db) == 1
    assert len(fake_producer.sent) == 2


def test_unique_constraint_blocks_double_payment(db, fake_producer, make_sub):
    """Even if a subscription is (wrongly) still due, the DB refuses a 2nd payment for the period."""
    sub = make_sub(days=0, status=SubscriptionStatus.CONFIRMED)
    db.add(Payment(subscription_id=sub.id, user_id=sub.user_id, amount_inr=799, status=PaymentStatus.SUCCESS,
                   period_start=sub.renewal_date, period_end=sub.renewal_date + timedelta(days=29)))
    db.commit()

    summary = run_renewals(db)
    assert (summary["renewed"], summary["skipped"]) == (0, 1)
    assert payment_count(db) == 1
    db.expire_all()
    assert db.get(Subscription, sub.id).status == SubscriptionStatus.CONFIRMED  # rolled back, unchanged
    assert fake_producer.sent == []


def test_billing_history_endpoint_newest_first(client, db, fake_producer, make_sub):
    sub = make_sub(days=-1, status=SubscriptionStatus.CONFIRMED)
    run_renewals(db)                                   # pays period starting yesterday
    db.expire_all()
    renewed = db.get(Subscription, sub.id)
    renewed.renewal_date = renewed.renewal_date - timedelta(days=29)  # pretend the next renewal is due today
    renewed.status = SubscriptionStatus.CONFIRMED
    db.commit()
    run_renewals(db)

    payments = client.get(f"/users/{sub.user_id}/payments").json()
    assert len(payments) == 2
    assert payments[0]["id"] == 2                      # newest first
    assert payments[0]["plan_name"] == "Premium"
