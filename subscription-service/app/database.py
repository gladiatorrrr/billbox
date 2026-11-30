from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

# The engine manages a pool of connections to PostgreSQL.
# pool_pre_ping checks a connection is still alive before using it.
engine = create_engine(settings.database_url, pool_pre_ping=True)

# A factory that creates new Session objects (one per request).
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """Parent class for all table models in models.py."""


def get_db():
    """FastAPI dependency: open a session for one request, always close it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
