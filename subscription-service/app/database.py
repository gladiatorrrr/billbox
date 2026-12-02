"""
database.py — how our app connects to PostgreSQL.

This file creates 4 things that the rest of the app uses:
  1. engine        -> the actual connection to the database (with a pool of reusable connections)
  2. SessionLocal  -> a "factory" that creates Session objects
  3. Base          -> the parent class every table in models.py inherits from
  4. get_db()      -> gives each API request its own Session, and closes it afterwards

Key idea — what is a Session?
  A Session is your "workspace" for talking to the database during one piece of work.
  You load objects, change them, add new ones... and nothing is saved until you call
  db.commit(). Then everything is saved together in ONE transaction (all or nothing).
"""

# create_engine: builds the object that manages connections to the database
from sqlalchemy import create_engine

# DeclarativeBase: parent class for our table classes
# sessionmaker:    creates a factory that produces Session objects
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# settings holds the values read from billbox/.env (see config.py)
from app.config import settings

# ---------------------------------------------------------------------------
# 1. The engine
# ---------------------------------------------------------------------------
# settings.database_url looks like:
#   postgresql+psycopg://billbox:password@localhost:5432/billbox
#
# The engine does NOT open a connection right now. It opens one the first time
# we actually need the database, and then keeps a small "pool" of open
# connections to reuse. (Opening a fresh connection for every request is slow.)
#
# pool_pre_ping=True -> before handing out a connection from the pool, quickly
# check it is still alive. If Postgres was restarted, old connections are dead;
# this option silently replaces them instead of crashing your request.
engine = create_engine(settings.database_url, pool_pre_ping=True)


# ---------------------------------------------------------------------------
# 2. The session factory
# ---------------------------------------------------------------------------
# SessionLocal is not a session itself — calling SessionLocal() creates a NEW one.
#
# bind=engine             -> sessions created here use our engine (our database)
# autoflush=False         -> don't send pending changes to the DB automatically
#                            before every query; only when we commit. Fewer surprises.
# expire_on_commit=False  -> after commit(), keep the object's values in memory.
#                            (Default True would force a new SELECT every time you
#                            read an attribute after committing.)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


# ---------------------------------------------------------------------------
# 3. Base class for tables
# ---------------------------------------------------------------------------
# Every class in models.py does `class User(Base)`.
# Base keeps a list of all those tables in Base.metadata.
# Alembic reads Base.metadata to know what the tables SHOULD look like.
class Base(DeclarativeBase):
    """Parent class for all table models in models.py."""


# ---------------------------------------------------------------------------
# 4. One session per request
# ---------------------------------------------------------------------------
# This is a FastAPI "dependency". In a router you write:
#
#     def get_user(user_id: int, db: Session = Depends(get_db)):
#
# and FastAPI will:
#   a) call get_db() and run it up to `yield`  -> a new session is created
#   b) pass that session into your function as `db`
#   c) after your function finishes (or crashes!), continue after `yield`
#      -> the `finally` block runs and the session is closed
#
# Closing the session returns its connection to the pool. If we forgot this,
# connections would leak and the app would eventually stop working.
def get_db():
    """FastAPI dependency: open a session for one request, always close it afterwards."""
    db = SessionLocal()
    try:
        yield db          # hand the session to the route function
    finally:
        db.close()        # ALWAYS runs, even if the route raised an error
