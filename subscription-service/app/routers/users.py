from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import EmailStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Payment, Subscription, User
from app.schemas import PaymentOut, SubscriptionOut, UserCreate, UserOut

router = APIRouter(prefix="/users", tags=["users"])


def get_user_or_404(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {user_id} not found")
    return user


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(data: UserCreate, db: Session = Depends(get_db)):
    user = User(name=data.name, email=data.email.lower())
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # The UNIQUE constraint on email was violated -> someone already has this email
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, f"Email {data.email} is already registered") from None
    db.refresh(user)  # reload to get id and created_at filled in by PostgreSQL
    return user


# Must come BEFORE "/{user_id}": FastAPI checks routes in order, and "/{user_id}" would
# otherwise grab "/users/by-email" and fail trying to turn "by-email" into a number.
@router.get("/by-email", response_model=UserOut)
def get_user_by_email(email: EmailStr, db: Session = Depends(get_db)):
    """Find a user by email (used by the dashboard's demo login). 404 if nobody has it."""
    user = db.scalar(select(User).where(User.email == email.lower()))  # emails are stored lowercase
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No user with email {email}")
    return user


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: Session = Depends(get_db)):
    return get_user_or_404(db, user_id)


@router.get("/{user_id}/subscriptions", response_model=list[SubscriptionOut])
def list_user_subscriptions(user_id: int, db: Session = Depends(get_db)):
    get_user_or_404(db, user_id)
    query = select(Subscription).where(Subscription.user_id == user_id).order_by(Subscription.id)
    return db.scalars(query).all()


@router.get("/{user_id}/payments", response_model=list[PaymentOut])
def list_user_payments(user_id: int, db: Session = Depends(get_db)):
    """Billing history, newest first (id breaks ties when two payments have the same time)."""
    get_user_or_404(db, user_id)
    query = (
        select(Payment)
        .where(Payment.user_id == user_id)
        # load each payment's subscription + plan up front (for plan_name), avoiding N+1
        .options(selectinload(Payment.subscription).selectinload(Subscription.plan))
        .order_by(Payment.created_at.desc(), Payment.id.desc())
    )
    return db.scalars(query).all()
