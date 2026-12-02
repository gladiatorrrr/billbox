"""
config.py — all settings for notification-service, read from billbox/.env.

Each field below is filled from the .env key with the same name (case doesn't matter):
    smtp_host  <-  SMTP_HOST
Real environment variables override .env (handy for tests and Docker later), e.g.:
    REDIS_DB=1 python -m app.main
Fields with a default are optional; fields without one are required.
Values are converted to the field's type: "1025" -> 1025, "true" -> True, "[1,2,4]" -> [1, 2, 4].

Other files use it like this:
    from app.config import settings
    settings.smtp_host
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# billbox/.env  (app/ -> notification-service/ -> billbox/)
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # extra="ignore" -> skip .env keys this service doesn't use (Postgres...)
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # ---------- Kafka ----------  (used in consumer.py)
    kafka_bootstrap_servers: str = "localhost:9092"
    reminder_topic: str = "renewal-reminders"
    billing_topic: str = "billing-events"       # PAYMENT_SUCCEEDED / SUBSCRIPTION_ENDED (Step 6)
    reminder_topic_partitions: int = 3          # partitions for every topic we create
    # Each source topic gets its own dead-letter topic: <topic> + suffix,
    # e.g. renewal-reminders-dlq and billing-events-dlq
    dlq_suffix: str = "-dlq"
    # All copies of this service share this group id -> Kafka splits the partitions between them
    consumer_group: str = "notification-service"

    # ---------- Redis ----------  (used in dedup.py)
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_password: str = ""          # filled from REDIS_PASSWORD in .env
    redis_db: int = 0                 # Redis has 16 numbered databases (0-15); tests used 1
    dedup_ttl_days: int = 30          # how long we remember "this event was already emailed"
    lock_ttl_seconds: int = 120       # how long a "processing" lock lives if a worker crashes mid-send

    # ---------- Email (SMTP) ----------  (used in email_sender.py)
    # Defaults = Mailpit from docker-compose. For Gmail see .env.example.
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""               # empty -> don't log in (Mailpit doesn't need it)
    smtp_password: str = ""
    smtp_use_tls: bool = False        # True -> upgrade the connection with STARTTLS (Gmail: port 587)
    smtp_from: str = "BillBox <no-reply@billbox.local>"
    smtp_timeout_seconds: int = 10

    # ---------- Retries ----------  (used in email_sender.py)
    # Wait this many seconds before retry 1, 2, 3 -> 1 try + 3 retries = 4 attempts in total
    # In .env write it as JSON: RETRY_DELAYS_SECONDS=[2,5,10]
    retry_delays_seconds: list[int] = [1, 2, 4]


# Created once when this file is first imported; every other file shares this object.
settings = Settings()
