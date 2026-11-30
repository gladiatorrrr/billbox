from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import SubscriptionStatus


# ---------- Users ----------
class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr


class UserOut(BaseModel):
    # from_attributes=True lets Pydantic read data from a SQLAlchemy object (user.name, user.email...)
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: EmailStr
    created_at: datetime


# ---------- Plans ----------
class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    price_inr: int
    billing_cycle_days: int


# ---------- Subscriptions ----------
class SubscriptionCreate(BaseModel):
    user_id: int
    plan_id: int
    start_date: date | None = None  # if not given, today is used


class PlanChange(BaseModel):
    plan_id: int


class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    plan: PlanOut  # nested: the full plan, not just its id
    start_date: date
    renewal_date: date
    status: SubscriptionStatus
    created_at: datetime
    updated_at: datetime
