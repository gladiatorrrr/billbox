"""
events.py — the shape of every event we accept, checked with Pydantic.

Three event types, from two topics:
    renewal-reminders:  RENEWAL_REMINDER
    billing-events:     PAYMENT_SUCCEEDED, SUBSCRIPTION_ENDED

Each event is validated before use: missing fields, wrong types ("price_inr": "abc"),
bad emails or an UNKNOWN event_type raise a ValidationError -> consumer.py sends the
message to the DLQ.

Why validate at all? Kafka doesn't check what's inside a message — it's just bytes.
A bug in the producer, or someone publishing by hand, could put anything there.
Checking at the door means the rest of our code can trust every field.

Picking the right class: a "discriminated union" (AnyEvent at the bottom).
Pydantic looks at the "event_type" field FIRST and then validates the rest against
the matching class only. So the error messages are about the right event type.

Usage (in consumer.py):
    event = parse_event(msg.value())       # bytes -> ReminderEvent | PaymentSucceededEvent | ...
"""

from datetime import date, datetime
from typing import Annotated, Literal  # Literal["X"] = "this field must be exactly the text X"

from pydantic import BaseModel, EmailStr, Field, TypeAdapter


class BaseEvent(BaseModel):
    """Fields every event has. The classes below add their own fields."""

    event_id: str = Field(min_length=1)            # unique per real-world fact; the Redis dedup key
    user_id: int
    user_email: EmailStr                           # must look like a real email (needs pydantic[email])
    user_name: str
    plan_name: str
    created_at: datetime                           # ISO text -> datetime object


class ReminderEvent(BaseEvent):
    """'Your plan renews soon' — from the daily 09:00 reminder job."""

    event_type: Literal["RENEWAL_REMINDER"]        # e.g. event_id "1-2026-12-08-7"
    subscription_id: int
    price_inr: int
    renewal_date: date                             # "2026-12-08" -> date(2026, 12, 8)
    days_before: int = Field(ge=0)                 # the reminder TIER (7 / 3 / 1); ge=0 -> ">= 0"
    # The real number of days left (Step 6). Can differ from the tier when a reminder is sent late.
    # Optional so events from before Step 6 still work (then days_before is used).
    days_left: int | None = None

    # Signed Continue / Cancel links, built by subscription-service (Step 5).
    # Optional (default None) on purpose: events published BEFORE Step 5 don't have them.
    # They still get an email (just without buttons) instead of being rejected as malformed.
    # This is "backward compatible": new code still accepts old messages.
    confirm_url: str | None = None
    cancel_url: str | None = None


class PaymentSucceededEvent(BaseEvent):
    """A renewal was paid — from the 00:30 renewal job. Becomes a receipt email."""

    event_type: Literal["PAYMENT_SUCCEEDED"]       # e.g. event_id "renewal-1-2026-12-09"
    payment_id: int
    subscription_id: int
    amount_inr: int
    period_start: date
    period_end: date                               # last day covered (inclusive)
    next_renewal_date: date


class SubscriptionEndedEvent(BaseEvent):
    """A subscription ended on its renewal day — cancelled, or no reply."""

    event_type: Literal["SUBSCRIPTION_ENDED"]      # e.g. event_id "ended-1-2026-12-09"
    subscription_id: int
    reason: Literal["cancelled", "no_reply"]
    ended_on: date


# "One of these three, chosen by the event_type field"
AnyEvent = Annotated[
    ReminderEvent | PaymentSucceededEvent | SubscriptionEndedEvent,
    Field(discriminator="event_type"),
]
_any_event = TypeAdapter(AnyEvent)  # TypeAdapter lets us validate a Union (not just one class)


def parse_event(raw: bytes) -> ReminderEvent | PaymentSucceededEvent | SubscriptionEndedEvent:
    """bytes -> JSON -> the right checked event object. Raises pydantic.ValidationError if invalid."""
    return _any_event.validate_json(raw)
