"""Dev-only endpoints for testing. main.py only includes this router when APP_ENV=dev."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.jobs.renewal_reminders import run_renewal_reminders
from app.jobs.renewals import run_renewals
from app.models import Subscription
from app.schemas import ReminderRunSummary, RenewalDateChange, RenewalRunSummary, SubscriptionOut
from app.timeutils import today_local

router = APIRouter(prefix="/admin", tags=["admin (dev only)"])


@router.post("/run-reminders", response_model=ReminderRunSummary)
def run_reminders_now(db: Session = Depends(get_db)):
    """Run the daily reminder job immediately (same code the 09:00 scheduler runs)."""
    return run_renewal_reminders(db)


@router.post("/run-renewals", response_model=RenewalRunSummary)
def run_renewals_now(db: Session = Depends(get_db)):
    """Run the renewal-day job immediately (same code the 00:30 scheduler runs)."""
    return run_renewals(db)


@router.patch("/subscriptions/{subscription_id}/renewal-date", response_model=SubscriptionOut)
def set_renewal_date(subscription_id: int, data: RenewalDateChange, db: Session = Depends(get_db)):
    """Move a subscription's renewal_date to today + N days, so you can trigger reminders now.

    Also clears last_reminder_sent_at, otherwise the "already reminded today" rule
    would block a second test on the same day.
    """
    sub = db.get(Subscription, subscription_id)
    if sub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Subscription {subscription_id} not found")

    sub.renewal_date = today_local() + timedelta(days=data.days_from_today)
    sub.last_reminder_sent_at = None
    db.commit()
    db.refresh(sub)
    return sub
