"""
scheduler.py — runs the reminder job every day at 09:00 Asia/Kolkata.

BackgroundScheduler runs inside our FastAPI process, in its own background thread.
It wakes up at the scheduled time, calls our function, and goes back to sleep.
start_scheduler() / stop_scheduler() are called from main.py's lifespan.

Note: if you ever run several copies of this service (e.g. uvicorn --workers 4),
EACH copy has its own scheduler and the job would run 4 times. Fine for now.
"""

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import settings
from app.database import SessionLocal
from app.jobs.renewal_reminders import run_renewal_reminders
from app.jobs.renewals import run_renewals

logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler(timezone=settings.timezone)


def scheduled_reminder_run() -> None:
    """What the scheduler calls. There's no HTTP request here, so we open our own DB session."""
    with SessionLocal() as db:
        try:
            run_renewal_reminders(db)
        except Exception:
            # Log the full error. Without this, a crash would only be visible in APScheduler's logs.
            logger.exception("Scheduled reminder job failed")


def scheduled_renewal_run() -> None:
    """Renewal-day job (Step 6): payments for CONFIRMED, endings for CANCELLED / no reply."""
    with SessionLocal() as db:
        try:
            run_renewals(db)
        except Exception:
            logger.exception("Scheduled renewal job failed")


def start_scheduler() -> None:
    # 00:30 — just after midnight, so renewals happen at the START of the renewal day,
    # and long before the 09:00 reminder job (which then sees the new renewal dates).
    scheduler.add_job(
        scheduled_renewal_run,
        CronTrigger(hour=0, minute=30, timezone=settings.timezone),
        id="renewals",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
    )
    scheduler.add_job(
        scheduled_reminder_run,
        # "cron" style: every day at 09:00 in Asia/Kolkata
        CronTrigger(hour=9, minute=0, timezone=settings.timezone),
        id="renewal_reminders",
        replace_existing=True,
        # If the app was down at 09:00 but starts by 10:00, still run today's job
        misfire_grace_time=3600,
        # If several runs were missed, run only once to catch up
        coalesce=True,
    )
    scheduler.start()
    logger.info(
        "Scheduler started. Next renewal run: %s | next reminder run: %s",
        scheduler.get_job("renewals").next_run_time,
        scheduler.get_job("renewal_reminders").next_run_time,
    )


def stop_scheduler() -> None:
    # wait=True -> if the job is running right now, let it finish first
    scheduler.shutdown(wait=True)
    logger.info("Scheduler stopped")
