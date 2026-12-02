"""Small helpers so every part of the app agrees on what "today" means.

Why not just date.today()? That uses the computer's timezone. If this ever runs on a
server set to UTC, "today" would be wrong between 00:00 and 05:30 India time.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.config import settings

TZ = ZoneInfo(settings.timezone)  # Asia/Kolkata


def now_local() -> datetime:
    """Current date+time in the business timezone (timezone-aware)."""
    return datetime.now(TZ)


def today_local() -> date:
    """Today's date in the business timezone."""
    return now_local().date()


def start_of_today_local() -> datetime:
    """Today at 00:00 in the business timezone, e.g. 2026-12-01 00:00+05:30."""
    return datetime.combine(today_local(), datetime.min.time(), tzinfo=TZ)
