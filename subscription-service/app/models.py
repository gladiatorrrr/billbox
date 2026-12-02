"""
models.py — our database tables, written as Python classes (SQLAlchemy ORM).

ORM = Object Relational Mapper. Instead of writing SQL like
    INSERT INTO users (name, email) VALUES ('Asha', 'asha@example.com')
we write Python:
    db.add(User(name="Asha", email="asha@example.com"))
and SQLAlchemy writes the SQL for us.

Rules of thumb:
  - one class   = one table
  - one attribute (with mapped_column) = one column
  - one object  = one row

IMPORTANT: changing this file does NOT change the real database by itself.
After editing, create and run an Alembic migration:
    alembic revision --autogenerate -m "describe change"
    alembic upgrade head
"""

import enum  # Python's built-in enum (a fixed set of named values)
from datetime import date, datetime  # Python date (2026-12-01) and datetime (date + time)

# Column types and helpers from SQLAlchemy:
#   Date, DateTime, Integer, String -> column data types
#   Enum       -> a column that only allows values from our Python enum
#   ForeignKey -> "this column points to a row in another table"
#   func       -> lets us call SQL functions, e.g. func.now() -> NOW() in Postgres
from sqlalchemy import Date, DateTime, Enum, ForeignKey, Integer, String, UniqueConstraint, func

# Mapped        -> type hint that tells SQLAlchemy the Python type of a column
# mapped_column -> defines the column's details (type, unique, default, ...)
# relationship  -> a Python shortcut to related objects (not a real column)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base  # every table class must inherit from Base


# ---------------------------------------------------------------------------
# Subscription status
# ---------------------------------------------------------------------------
# A fixed list of allowed statuses. In PostgreSQL this becomes a real ENUM type
# called "subscription_status", so the database itself rejects any other value.
#
# Inheriting from `str` makes each value behave like a normal string,
# so it turns into JSON as plain text: "ACTIVE".
#
# Planned life cycle (later steps will use these):
#   ACTIVE        -> just created / renewed
#   REMINDER_SENT -> scheduler sent the "renewal in 7 days" email
#   CONFIRMED     -> user clicked "Continue" in the email
#   CANCELLED     -> user cancelled (via API or the email's "Cancel" link)
#   EXPIRED       -> renewal date passed without action
class SubscriptionStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    REMINDER_SENT = "REMINDER_SENT"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


# ---------------------------------------------------------------------------
# users table
# ---------------------------------------------------------------------------
class User(Base):
    # The real table name in PostgreSQL
    __tablename__ = "users"

    # Mapped[int] -> Python type is int, and the column is NOT NULL (required).
    #               (Mapped[int | None] would allow NULL / empty.)
    # primary_key=True -> unique ID for each row; Postgres auto-increments it (1, 2, 3...)
    id: Mapped[int] = mapped_column(primary_key=True)

    # String(100) -> VARCHAR(100): text up to 100 characters
    name: Mapped[str] = mapped_column(String(100))

    # unique=True -> Postgres REFUSES a second row with the same email
    #               (routers/users.py catches that error and returns 409)
    # index=True  -> builds an index so searching by email is fast
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)

    # DateTime(timezone=True) -> stores date + time + timezone (TIMESTAMPTZ)
    # server_default=func.now() -> PostgreSQL fills this in itself when the row is
    #                              inserted, so we never set it in Python
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # NOT a column. A Python shortcut: user.subscriptions gives a list of this
    # user's Subscription objects (SQLAlchemy runs the SELECT for us).
    # back_populates="user" links it to Subscription.user below (two-way link).
    # "Subscription" is in quotes because that class is defined further down.
    subscriptions: Mapped[list["Subscription"]] = relationship(back_populates="user")


# ---------------------------------------------------------------------------
# plans table
# ---------------------------------------------------------------------------
class Plan(Base):
    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(primary_key=True)

    # "Basic", "Standard", "Premium" — unique so we can't create two "Basic" plans
    name: Mapped[str] = mapped_column(String(50), unique=True)

    # Whole rupees, e.g. 199. (Real billing systems often store paise — 19900 —
    # so they can represent ₹199.50 without decimal rounding problems.)
    price_inr: Mapped[int] = mapped_column(Integer)

    # How long one billing period is. default=30 -> used if we don't give a value
    # when creating a Plan in Python.
    billing_cycle_days: Mapped[int] = mapped_column(Integer, default=30)


# ---------------------------------------------------------------------------
# subscriptions table — connects a user to a plan
# ---------------------------------------------------------------------------
class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)

    # ForeignKey("users.id") -> this value MUST be the id of an existing user.
    #   Postgres refuses to insert a subscription for user 999 if user 999 doesn't exist.
    # index=True -> fast lookups for "all subscriptions of user X"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    # Must be the id of an existing plan
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"))

    # Date -> only a date, no time (e.g. 2026-12-01)
    start_date: Mapped[date] = mapped_column(Date)

    # start_date + plan.billing_cycle_days (calculated in routers/subscriptions.py)
    # Indexed because the future daily scheduler will search
    # "which renewals are in the next 7 days?" every day.
    renewal_date: Mapped[date] = mapped_column(Date, index=True)

    # Enum(SubscriptionStatus, name="subscription_status")
    #   -> uses the enum above; "subscription_status" is the type's name in Postgres
    # default=ACTIVE -> used if we create a Subscription in Python without a status
    status: Mapped[SubscriptionStatus] = mapped_column(
        Enum(SubscriptionStatus, name="subscription_status"),
        default=SubscriptionStatus.ACTIVE,
    )

    # When the reminder job last published a reminder for this subscription.
    # Mapped[datetime | None] -> nullable: NULL means "never reminded yet".
    # The job skips a subscription if this is already today, so running the job
    # twice in one day doesn't send the same reminder twice.
    last_reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Set once by Postgres when the row is created
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # server_default -> Postgres sets it when the row is created
    # onupdate       -> SQLAlchemy sets a new timestamp every time the row is UPDATEd
    #                   (e.g. when we change the plan or cancel)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # relationship() lets us write subscription.user / subscription.plan in Python.
    # Not columns — SQLAlchemy uses user_id / plan_id above to fetch the related row.
    user: Mapped[User] = relationship(back_populates="subscriptions")
    plan: Mapped[Plan] = relationship()  # one-way: we never need plan.subscriptions


# ---------------------------------------------------------------------------
# payments table — one row per billing period of a subscription (Step 6)
# ---------------------------------------------------------------------------
class PaymentStatus(str, enum.Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"   # not used yet (payments are simulated and always succeed)


class Payment(Base):
    __tablename__ = "payments"
    # UniqueConstraint: PostgreSQL refuses a SECOND payment for the same subscription
    # and the same period_start. This is what makes the renewal job safe to run twice:
    # even if our Python code had a bug, the database itself blocks a double charge.
    __table_args__ = (UniqueConstraint("subscription_id", "period_start", name="uq_payments_subscription_period"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    subscription_id: Mapped[int] = mapped_column(ForeignKey("subscriptions.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)  # indexed: billing history per user
    amount_inr: Mapped[int] = mapped_column(Integer)
    status: Mapped[PaymentStatus] = mapped_column(Enum(PaymentStatus, name="payment_status"))
    # The period this payment covers, both days included: e.g. 09 Dec 2026 – 07 Jan 2027
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    subscription: Mapped[Subscription] = relationship()

    @property
    def plan_name(self) -> str:
        """Plan name for billing history (Step 7). Not a column: read through the subscription.

        Note: this is the subscription's CURRENT plan. If the user changed plan after
        paying, older rows would show the new name (amount_inr is still the real amount).
        Storing plan_name on the payment row itself would fix that (a later migration).
        """
        return self.subscription.plan.name
