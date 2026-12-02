"""handle_message tests (fake Kafka message, fake DLQ producer, fake email sender) + retry logic."""

import smtplib

import pytest
from conftest import FakeMessage, FakeProducer

from app import consumer, email_sender
from app.config import settings
from app.email_sender import EmailSendError, send_with_retry


# ---------------------------------------------------------------- sent / duplicate
def test_valid_reminder_is_sent_and_marked(fake_redis, dlq, sender, reminder_event):
    outcome = consumer.handle_message(FakeMessage(reminder_event), dlq)
    assert outcome == consumer.SENT
    assert sender.sent[0]["to"] == "asha@example.com"
    assert sender.sent[0]["subject"] == "Your Premium plan renews in 7 days"
    assert "actions/confirm?token=abc" in sender.sent[0]["html"]
    assert fake_redis.get(f"notified:{reminder_event['event_id']}") == "sent"
    assert dlq.messages == []


def test_duplicate_is_skipped(fake_redis, dlq, sender, reminder_event):
    consumer.handle_message(FakeMessage(reminder_event, offset=0), dlq)
    outcome = consumer.handle_message(FakeMessage(reminder_event, offset=1), dlq)
    assert outcome == consumer.DUPLICATE
    assert len(sender.sent) == 1


def test_old_reminder_without_links_still_sent_without_buttons(fake_redis, dlq, sender, reminder_event):
    del reminder_event["confirm_url"], reminder_event["cancel_url"], reminder_event["days_left"]
    assert consumer.handle_message(FakeMessage(reminder_event), dlq) == consumer.SENT
    assert "Yes, continue" not in sender.sent[0]["html"]


# ---------------------------------------------------------------- routing by event_type
def test_payment_event_sends_receipt(fake_redis, dlq, sender, payment_event):
    msg = FakeMessage(payment_event, topic=settings.billing_topic)
    assert consumer.handle_message(msg, dlq) == consumer.SENT
    email = sender.sent[0]
    assert email["subject"] == "Payment received: ₹799 for your Premium plan"
    assert "Receipt no.:   #7" in email["text"]
    assert "09 December 2026 – 07 January 2027" in email["text"]


@pytest.mark.parametrize(("reason", "phrase"), [("cancelled", "As you requested"), ("no_reply", "didn't hear back")])
def test_ended_event_wording_depends_on_reason(fake_redis, dlq, sender, ended_event, reason, phrase):
    ended_event["reason"] = reason
    consumer.handle_message(FakeMessage(ended_event, topic=settings.billing_topic), dlq)
    assert sender.sent[0]["subject"] == "Your Premium plan has ended"
    assert phrase in sender.sent[0]["text"]


# ---------------------------------------------------------------- DLQ
def test_malformed_json_goes_to_dlq_unchanged(fake_redis, dlq, sender):
    raw = b'{"event_id": broken'
    outcome = consumer.handle_message(FakeMessage(raw, key=b"9", offset=4), dlq)
    assert outcome == consumer.DEAD_LETTERED
    dead = dlq.messages[0]
    assert dead["topic"] == f"{settings.reminder_topic}-dlq"
    assert (dead["key"], dead["value"]) == (b"9", raw)               # original bytes kept for replay
    assert dead["headers"]["dlq.error_type"] == "MALFORMED"
    assert dead["headers"]["dlq.original_offset"] == "4"
    assert sender.sent == []


def test_missing_fields_and_unknown_type_go_to_their_topics_dlq(fake_redis, dlq, sender, payment_event):
    del payment_event["amount_inr"]
    consumer.handle_message(FakeMessage(payment_event, topic=settings.billing_topic), dlq)
    unknown = {"event_type": "REFUND_ISSUED", "event_id": "r1"}
    consumer.handle_message(FakeMessage(unknown, topic=settings.billing_topic), dlq)
    assert [m["topic"] for m in dlq.messages] == [f"{settings.billing_topic}-dlq"] * 2
    assert "amount_inr" in dlq.messages[0]["headers"]["dlq.error"]
    assert "REFUND_ISSUED" in dlq.messages[1]["headers"]["dlq.error"]


def test_send_failure_goes_to_dlq_and_releases_lock(fake_redis, dlq, sender, reminder_event):
    sender.fail = True
    outcome = consumer.handle_message(FakeMessage(reminder_event), dlq)
    assert outcome == consumer.DEAD_LETTERED
    assert dlq.messages[0]["headers"]["dlq.error_type"] == "SEND_FAILED"
    assert "Connection refused" in dlq.messages[0]["headers"]["dlq.error"]
    assert fake_redis.get(f"notified:{reminder_event['event_id']}") is None   # lock released

    sender.fail = False                                                          # e.g. replayed later
    assert consumer.handle_message(FakeMessage(reminder_event), dlq) == consumer.SENT


def test_dlq_write_failure_raises_so_offset_is_not_committed(fake_redis, sender):
    with pytest.raises(RuntimeError, match="DLQ publish failed"):
        consumer.handle_message(FakeMessage(b"not json"), FakeProducer(fail=True))


# ---------------------------------------------------------------- retries with backoff
def test_send_with_retry_succeeds_on_third_attempt(monkeypatch):
    calls, waits = [], []

    def flaky_send(*args):
        calls.append(1)
        if len(calls) < 3:
            raise smtplib.SMTPServerDisconnected("server went away")

    monkeypatch.setattr(email_sender, "send_email", flaky_send)
    monkeypatch.setattr(email_sender.time, "sleep", waits.append)
    assert send_with_retry("a@example.com", "s", "t", "h") == 3
    assert waits == [1, 2]


def test_send_with_retry_gives_up_after_four_attempts(monkeypatch):
    waits = []

    def always_fail(*args):
        raise ConnectionRefusedError(111, "Connection refused")

    monkeypatch.setattr(email_sender, "send_email", always_fail)
    monkeypatch.setattr(email_sender.time, "sleep", waits.append)
    with pytest.raises(EmailSendError, match="after 4 attempts"):
        send_with_retry("a@example.com", "s", "t", "h")
    assert waits == [1, 2, 4]
