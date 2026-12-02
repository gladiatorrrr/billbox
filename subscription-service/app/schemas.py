"""
schemas.py — the shape of data going IN and OUT of our API (Pydantic models).

models.py vs schemas.py:
  - models.py  (SQLAlchemy) describes the DATABASE tables.
  - schemas.py (Pydantic)   describes the JSON the API RECEIVES and SENDS.

Naming convention used here:
  - XxxCreate / PlanChange -> what the client SENDS us (request body)
  - XxxOut                 -> what we SEND BACK (response)

What Pydantic does for us automatically:
  - Checks types: "user_id": "abc" is rejected because user_id must be an int
  - Converts:     "2026-12-01" (text in JSON) becomes a Python date object
  - Validates:    EmailStr rejects "not-an-email"
  - Filters:      a response only contains the fields listed in the Out schema
If the input is invalid, FastAPI returns an error (400 in our app, see main.py)
BEFORE our route function even runs.
"""

from datetime import date, datetime

# BaseModel  -> parent class for every schema
# ConfigDict -> settings for a schema (we use it for from_attributes)
# EmailStr   -> a str that must be a valid email address
# Field      -> extra rules for a field, e.g. min/max length
from pydantic import BaseModel, ConfigDict, EmailStr, Field

# We reuse the same enum as the database, so the API and DB always agree
# on which statuses exist.
from app.models import PaymentStatus, SubscriptionStatus

# ===========================================================================
# Users
# ===========================================================================

# Body of POST /users. Example JSON:
#   {"name": "Asha", "email": "asha@example.com"}
# No id or created_at here — the database creates those, the client must not send them.
class UserCreate(BaseModel):
    # Field(min_length=1, max_length=100) -> "" is rejected; max 100 chars (same as the DB column)
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr


# Response for user endpoints. Example JSON:
#   {"id": 1, "name": "Asha", "email": "asha@example.com", "created_at": "2026-11-30T12:54:58Z"}
class UserOut(BaseModel):
    # from_attributes=True lets Pydantic read data from a SQLAlchemy object
    # (user.name, user.email...) instead of needing a dict.
    # That is why a route can simply `return user` and FastAPI turns it into JSON.
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: EmailStr
    created_at: datetime   # sent as an ISO text string in JSON


# ===========================================================================
# Plans
# ===========================================================================

# Response for GET /plans (we never create plans through the API — seed.py does that,
# so there is no PlanCreate schema).
class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    price_inr: int
    billing_cycle_days: int


# ===========================================================================
# Subscriptions
# ===========================================================================

# Body of POST /subscriptions. Example JSON:
#   {"user_id": 1, "plan_id": 2, "start_date": "2026-12-01"}
# renewal_date and status are NOT here: the server calculates them.
class SubscriptionCreate(BaseModel):
    user_id: int
    plan_id: int
    # `date | None = None` -> optional. If the client leaves it out,
    # the router uses today's date.
    start_date: date | None = None


# Body of PATCH /subscriptions/{id}/plan. Example JSON:
#   {"plan_id": 3}
class PlanChange(BaseModel):
    plan_id: int


# Response for subscription endpoints. Example JSON:
#   {
#     "id": 1, "user_id": 1,
#     "plan": {"id": 2, "name": "Standard", "price_inr": 499, "billing_cycle_days": 30},
#     "start_date": "2026-12-01", "renewal_date": "2026-12-31",
#     "status": "ACTIVE", "created_at": "...", "updated_at": "..."
#   }
class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    # Nested schema: instead of just plan_id, we return the whole plan.
    # Pydantic reads subscription.plan (the relationship in models.py)
    # and converts it using PlanOut. Friendlier for the frontend.
    plan: PlanOut
    start_date: date
    renewal_date: date
    status: SubscriptionStatus   # sent as text, e.g. "ACTIVE"
    last_reminder_sent_at: datetime | None  # null until the reminder job has sent one
    created_at: datetime
    updated_at: datetime


# ===========================================================================
# Admin (dev only)
# ===========================================================================

# Body of PATCH /admin/subscriptions/{id}/renewal-date. Example JSON:
#   {"days_from_today": 7}
class RenewalDateChange(BaseModel):
    # ge=0 / le=365 -> must be between 0 and 365 (greater-or-equal / less-or-equal)
    days_from_today: int = Field(ge=0, le=365)


# Response of POST /admin/run-reminders. Example JSON:
#   {"run_date": "2026-12-01", "due": 2, "published": 2, "failed": 0,
#    "not_answered_by_kafka": 0, "event_ids": ["1-2026-12-08-7", "2-2026-12-04-3"]}
class ReminderRunSummary(BaseModel):
    run_date: date
    due: int                    # subscriptions that needed a reminder today
    published: int              # Kafka confirmed delivery
    failed: int                 # due - published (will be retried on the next run)
    not_answered_by_kafka: int  # still waiting for Kafka's answer when flush() timed out
    event_ids: list[str]


# ===========================================================================
# Payments (Step 6)
# ===========================================================================

# One row of GET /users/{id}/payments. Example JSON:
#   {"id": 1, "subscription_id": 1, "amount_inr": 799, "status": "SUCCESS",
#    "period_start": "2026-12-09", "period_end": "2027-01-07", "created_at": "..."}
class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    subscription_id: int
    plan_name: str        # read from Payment.plan_name (a Python property, not a column)
    amount_inr: int
    status: PaymentStatus
    period_start: date
    period_end: date      # last day covered (inclusive)
    created_at: datetime


# One line of the renewal job's summary, e.g.
#   {"subscription_id": 1, "action": "RENEWED", "event_id": "renewal-1-2026-12-09"}
class RenewalAction(BaseModel):
    subscription_id: int
    action: str          # RENEWED | EXPIRED | SKIPPED
    event_id: str | None


# Response of POST /admin/run-renewals
class RenewalRunSummary(BaseModel):
    run_date: date
    due: int                  # subscriptions with renewal_date <= today that needed processing
    renewed: int              # payment created, renewal_date moved forward
    expired: int              # status set to EXPIRED
    skipped: int              # already handled by another run (idempotency at work)
    events_published: int
    events_failed: int
    actions: list[RenewalAction]
