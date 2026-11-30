from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Subscription, User
from app.schemas import SubscriptionOut, UserCreate, UserOut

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
        raise HTTPException(status.HTTP_409_CONFLICT, f"Email {data.email} is already registered")
    db.refresh(user)  # reload to get id and created_at filled in by PostgreSQL
    return user


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: Session = Depends(get_db)):
    return get_user_or_404(db, user_id)


@router.get("/{user_id}/subscriptions", response_model=list[SubscriptionOut])
def list_user_subscriptions(user_id: int, db: Session = Depends(get_db)):
    get_user_or_404(db, user_id)
    query = select(Subscription).where(Subscription.user_id == user_id).order_by(Subscription.id)
    return db.scalars(query).all()
