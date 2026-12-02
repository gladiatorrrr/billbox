"""
actions.py — the Continue / Cancel links from the reminder email.

    GET  /actions/confirm?token=...   -> shows a page with a [Yes, continue] button. Changes NOTHING.
    POST /actions/confirm  (form)      -> checks the token again, sets CONFIRMED, shows success.
    GET  /actions/cancel?token=...    -> same idea for cancelling.
    POST /actions/cancel   (form)      -> sets CANCELLED.

Why GET only shows a page: email security scanners (Outlook, Gmail, antivirus) often
"click" every link in an email automatically to check it. If GET changed data, a scanner
could cancel someone's subscription without them ever touching it. Scanners don't
submit forms, so the real change happens only on POST (the button).

These return HTML pages (not JSON) because a person opens them in a browser.
"""

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Subscription, SubscriptionStatus
from app.timeutils import today_local
from app.tokens import TokenError, read_token

router = APIRouter(prefix="/actions", tags=["email actions"])

# HTML templates live in app/templates/ (Jinja2 escapes values automatically in .html files)
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")

# What each action changes the status to
TARGET_STATUS = {
    "confirm": SubscriptionStatus.CONFIRMED,
    "cancel": SubscriptionStatus.CANCELLED,
}
# Waiting for the user's answer -> either action is allowed
OPEN_STATUSES = {SubscriptionStatus.ACTIVE, SubscriptionStatus.REMINDER_SENT}
# Already answered -> may switch to the other answer, but only before the renewal date
ANSWERED_STATUSES = {SubscriptionStatus.CONFIRMED, SubscriptionStatus.CANCELLED}


class ActionNotAllowed(Exception):
    """The link is genuine, but the subscription's current state doesn't allow this action."""


def _nice_date(d: date) -> str:
    return d.strftime("%d %b %Y")  # "09 Dec 2026"


# ---------------------------------------------------------------------------
# The rules (used by both GET and POST, so they can never disagree)
# ---------------------------------------------------------------------------
def load_subscription(db: Session, token: str, action: str) -> Subscription:
    """Verify the token and load its subscription. Raises TokenError if the link is unusable."""
    subscription_id, renewal_date = read_token(token, action)

    sub = db.get(Subscription, subscription_id)
    if sub is None:
        raise TokenError("We couldn't find this subscription.")

    # The token was made for ONE specific renewal. If the renewal date has changed since
    # (e.g. the subscription moved to its next cycle), links from older emails stop working.
    if sub.renewal_date != renewal_date:
        raise TokenError("This link is out of date. Please use the button in your most recent email.")
    return sub


def decide(sub: Subscription, action: str) -> bool:
    """Can we apply `action` to `sub`?

    Returns True  -> yes, change the status
            False -> it's ALREADY in that status (nothing to do, not an error)
    Raises ActionNotAllowed -> this change isn't allowed
    """
    target = TARGET_STATUS[action]

    if sub.status == target:
        return False  # clicked twice -> fine, just say "already done"

    if sub.status in OPEN_STATUSES:
        return True

    if sub.status in ANSWERED_STATUSES:
        # Switching CONFIRMED <-> CANCELLED: only BEFORE the renewal day
        if today_local() < sub.renewal_date:
            return True
        raise ActionNotAllowed(
            f"Your choice can no longer be changed: the renewal date ({_nice_date(sub.renewal_date)}) has arrived."
        )

    # Only EXPIRED is left
    raise ActionNotAllowed("This subscription has already expired, so it can't be changed any more.")


# ---------------------------------------------------------------------------
# Page helpers
# ---------------------------------------------------------------------------
def result_page(request: Request, kind: str, title: str, message: str, status_code: int = status.HTTP_200_OK):
    return templates.TemplateResponse(
        request, "action_result.html", {"kind": kind, "title": title, "message": message}, status_code=status_code
    )


def error_page(request: Request, message: str):
    return result_page(request, "error", "This link can't be used", message, status.HTTP_400_BAD_REQUEST)


def already_page(request: Request, sub: Subscription, action: str):
    when, plan = _nice_date(sub.renewal_date), sub.plan.name
    if action == "confirm":
        return result_page(request, "info", "Already confirmed", f"Your {plan} plan is already set to renew on {when}.")
    message = f"Your {plan} plan is already cancelled and won't renew on {when}."
    return result_page(request, "info", "Already cancelled", message)


def question_page(request: Request, sub: Subscription, action: str, token: str):
    when = _nice_date(sub.renewal_date)
    if action == "confirm":
        title = f"Renew your {sub.plan.name} plan on {when}?"
        price, days = sub.plan.price_inr, sub.plan.billing_cycle_days
        message = f"Your {sub.plan.name} plan (₹{price:,} every {days} days) will continue."
        button = "Yes, continue"
    else:
        title = f"Cancel your {sub.plan.name} plan?"
        message = f"It will not renew on {when}. You can change your mind until then."
        button = "Yes, cancel"
    return templates.TemplateResponse(
        request,
        "action_question.html",
        {"title": title, "message": message, "button_text": button, "action": action,
         "token": token, "form_action": f"/actions/{action}"},
    )


def success_page(request: Request, sub: Subscription, action: str):
    when = _nice_date(sub.renewal_date)
    if action == "confirm":
        return result_page(request, "success", "You're all set", f"Your {sub.plan.name} plan will renew on {when}.")
    return result_page(
        request, "success", "Your subscription is cancelled", f"Your {sub.plan.name} plan won't renew on {when}."
    )


# ---------------------------------------------------------------------------
# Shared GET / POST logic
# ---------------------------------------------------------------------------
def show_question(request: Request, db: Session, token: str, action: str):
    """GET: validate and show the button. Never changes the database."""
    try:
        sub = load_subscription(db, token, action)
        if not decide(sub, action):
            return already_page(request, sub, action)
    except (TokenError, ActionNotAllowed) as e:
        return error_page(request, str(e))
    return question_page(request, sub, action, token)


def apply_action(request: Request, db: Session, token: str, action: str):
    """POST: validate AGAIN (never trust that the GET happened) and change the status."""
    try:
        sub = load_subscription(db, token, action)
        if not decide(sub, action):
            return already_page(request, sub, action)  # idempotent: second click changes nothing
    except (TokenError, ActionNotAllowed) as e:
        return error_page(request, str(e))

    sub.status = TARGET_STATUS[action]
    db.commit()
    db.refresh(sub)
    return success_page(request, sub, action)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
# token: str = "" -> a missing token shows our friendly error page instead of a JSON error.
# Form("") -> read "token" from the submitted HTML form (needs the python-multipart package).

@router.get("/confirm")
def confirm_question(request: Request, token: str = "", db: Session = Depends(get_db)):
    return show_question(request, db, token, "confirm")


@router.post("/confirm")
def confirm_submit(request: Request, token: str = Form(""), db: Session = Depends(get_db)):
    return apply_action(request, db, token, "confirm")


@router.get("/cancel")
def cancel_question(request: Request, token: str = "", db: Session = Depends(get_db)):
    return show_question(request, db, token, "cancel")


@router.post("/cancel")
def cancel_submit(request: Request, token: str = Form(""), db: Session = Depends(get_db)):
    return apply_action(request, db, token, "cancel")
