from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Plan, Subscription, SubscriptionStatus, User
from app.schemas import PlanChange, SubscriptionCreate, SubscriptionOut

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])

# A subscription in one of these states is finished and can't be changed any more.
CLOSED_STATUSES = {SubscriptionStatus.CANCELLED, SubscriptionStatus.EXPIRED}


def get_subscription_or_404(db: Session, subscription_id: int) -> Subscription:
    sub = db.get(Subscription, subscription_id)
    if sub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Subscription {subscription_id} not found")
    return sub


def get_plan_or_404(db: Session, plan_id: int) -> Plan:
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Plan {plan_id} not found")
    return plan


@router.post("", response_model=SubscriptionOut, status_code=status.HTTP_201_CREATED)
def create_subscription(data: SubscriptionCreate, db: Session = Depends(get_db)):
    if db.get(User, data.user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {data.user_id} not found")
    plan = get_plan_or_404(db, data.plan_id)

    start = data.start_date or date.today()
    sub = Subscription(
        user_id=data.user_id,
        plan_id=plan.id,
        start_date=start,
        renewal_date=start + timedelta(days=plan.billing_cycle_days),
        status=SubscriptionStatus.ACTIVE,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


@router.get("/{subscription_id}", response_model=SubscriptionOut)
def get_subscription(subscription_id: int, db: Session = Depends(get_db)):
    return get_subscription_or_404(db, subscription_id)


@router.patch("/{subscription_id}/plan", response_model=SubscriptionOut)
def change_plan(subscription_id: int, data: PlanChange, db: Session = Depends(get_db)):
    sub = get_subscription_or_404(db, subscription_id)
    new_plan = get_plan_or_404(db, data.plan_id)

    if sub.status in CLOSED_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot change plan of a {sub.status.value} subscription")
    if sub.plan_id == new_plan.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Subscription is already on the {new_plan.name} plan")

    # Keep the current renewal_date: the new plan's price applies from the next renewal.
    sub.plan_id = new_plan.id
    db.commit()
    db.refresh(sub)
    return sub


@router.post("/{subscription_id}/cancel", response_model=SubscriptionOut)
def cancel_subscription(subscription_id: int, db: Session = Depends(get_db)):
    sub = get_subscription_or_404(db, subscription_id)
    if sub.status in CLOSED_STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Subscription is already {sub.status.value}")

    sub.status = SubscriptionStatus.CANCELLED
    db.commit()
    db.refresh(sub)
    return sub
