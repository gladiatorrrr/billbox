"""Reminder job tests (Kafka replaced by fake_producer)."""

from datetime import timedelta

import pytest
from conftest import BASIC

from app.config import settings
from app.jobs.renewal_reminders import run_renewal_reminders, tier_for
from app.models import Subscription, SubscriptionStatus
from app.timeutils import today_local


@pytest.mark.parametrize(
    ("days_left", "tier"),
    [(8, None), (7, 7), (6, 7), (4, 7), (3, 3), (2, 3), (1, 1), (0, None), (-1, None)],
)
def test_tier_for(days_left, tier):
    assert tier_for(days_left) == tier


def test_picks_only_due_subscriptions(db, fake_producer, make_sub):
    due7 = make_sub(days=7)
    due3 = make_sub(days=3)
    due1 = make_sub(days=1)
    make_sub(days=8)    # too early
    make_sub(days=0)    # renewal day: renewal job's business, not a reminder
    make_sub(days=30)

    summary = run_renewal_reminders(db)

    renewal = lambda s: s.renewal_date.isoformat()  # noqa: E731
    assert summary["published"] == 3
    assert sorted(fake_producer.event_ids()) == sorted(
        [f"{due7.id}-{renewal(due7)}-7", f"{due3.id}-{renewal(due3)}-3", f"{due1.id}-{renewal(due1)}-1"]
    )


def test_skips_confirmed_cancelled_and_expired(db, fake_producer, make_sub):
    for status in (SubscriptionStatus.CONFIRMED, SubscriptionStatus.CANCELLED, SubscriptionStatus.EXPIRED):
        make_sub(days=7, status=status)
    assert run_renewal_reminders(db)["published"] == 0
    assert fake_producer.sent == []


def test_marks_reminder_sent_and_same_day_rerun_publishes_zero(db, fake_producer, make_sub):
    sub = make_sub(days=7)
    assert run_renewal_reminders(db)["published"] == 1

    db.refresh(sub)
    assert sub.status == SubscriptionStatus.REMINDER_SENT
    assert sub.last_reminder_sent_at is not None

    assert run_renewal_reminders(db)["published"] == 0
    assert len(fake_producer.sent) == 1


def test_missed_seven_day_run_is_caught_up_with_stable_event_id(db, fake_producer, make_sub):
    sub = make_sub(days=5)  # the job never ran on the 7-days-before day
    run_renewal_reminders(db)
    event = fake_producer.sent[0]["event"]
    assert event["event_id"] == f"{sub.id}-{sub.renewal_date.isoformat()}-7"  # tier in the id
    assert event["days_before"] == 7
    assert event["days_left"] == 5                                             # real number for the email


def test_next_tier_is_sent_after_earlier_tier(db, fake_producer, make_sub):
    sub = make_sub(days=3, status=SubscriptionStatus.REMINDER_SENT, reminded_days_ago=4)  # 7-day one was sent
    run_renewal_reminders(db)
    assert fake_producer.event_ids() == [f"{sub.id}-{sub.renewal_date.isoformat()}-3"]


def test_tier_already_sent_is_not_resent(db, fake_producer, make_sub):
    make_sub(days=2, status=SubscriptionStatus.REMINDER_SENT, reminded_days_ago=1)  # 3-day tier sent yesterday
    assert run_renewal_reminders(db)["published"] == 0


def test_event_content(db, fake_producer, make_sub, make_user):
    user = make_user(name="Asha", email="asha@example.com")
    make_sub(days=7, plan_id=BASIC, user=user)
    run_renewal_reminders(db)
    message = fake_producer.sent[0]
    event = message["event"]
    assert message["topic"] == settings.reminder_topic
    assert message["key"] == str(user.id)  # key = user_id -> same partition per user
    assert event["event_type"] == "RENEWAL_REMINDER"
    assert (event["user_email"], event["plan_name"], event["price_inr"]) == ("asha@example.com", "Basic", 199)
    assert event["confirm_url"].startswith(f"{settings.public_base_url}/actions/confirm?token=")
    assert event["cancel_url"].startswith(f"{settings.public_base_url}/actions/cancel?token=")


def test_failed_delivery_is_not_marked_and_retried_next_run(db, fake_producer, make_sub):
    sub = make_sub(days=7)
    fake_producer.fail_ids = {f"{sub.id}-{sub.renewal_date.isoformat()}-7"}
    summary = run_renewal_reminders(db)
    assert (summary["published"], summary["failed"]) == (0, 1)
    db.refresh(sub)
    assert sub.status == SubscriptionStatus.ACTIVE and sub.last_reminder_sent_at is None

    fake_producer.fail_ids = set()
    assert run_renewal_reminders(db)["published"] == 1


def test_window_uses_business_timezone_date(db, fake_producer, make_sub):
    sub = make_sub(days=7)
    run_renewal_reminders(db)
    stored = db.get(Subscription, sub.id)
    assert stored.renewal_date == today_local() + timedelta(days=7)
