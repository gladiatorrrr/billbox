from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# billbox/.env  (two folders up from this file: app/ -> subscription-service/ -> billbox/)
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # Read from the .env file; real environment variables override it.
    # extra="ignore" -> skip .env keys we don't use here (Redis...).
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # ---------- PostgreSQL ----------
    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    # ---------- Kafka ----------
    kafka_bootstrap_servers: str = "localhost:9092"
    reminder_topic: str = "renewal-reminders"
    reminder_topic_partitions: int = 3
    # PAYMENT_SUCCEEDED / SUBSCRIPTION_ENDED events (Step 6), same 3 partitions, key = user_id
    billing_topic: str = "billing-events"

    # ---------- Renewals ----------
    # What to do on the renewal date when the user never clicked Continue or Cancel:
    #   "expire" -> end the subscription (safe default: never charge without a "yes")
    #   "renew"  -> charge and renew anyway (classic auto-renew)
    no_reply_policy: Literal["expire", "renew"] = "expire"

    # ---------- Email action links (Continue / Cancel) ----------
    # Secret key that signs the links. No default on purpose: the app refuses to start
    # without one, so we never run with a guessable secret.
    token_secret: str
    # Start of every link in the emails, e.g. http://localhost:8001/actions/confirm?token=...
    public_base_url: str = "http://localhost:8001"

    # ---------- Frontend (CORS) ----------
    # Websites (origins) allowed to call this API from a browser. Comma-separated.
    # Only the React dev server by default: http://localhost:5173
    cors_origins: str = "http://localhost:5173"

    # ---------- App ----------
    # "dev" enables the /admin endpoints (run job now, set renewal dates). Anything else hides them.
    app_env: str = "dev"
    # Business timezone: "today", "7 days from today" and the 09:00 job all use this clock.
    timezone: str = "Asia/Kolkata"

    @property
    def database_url(self) -> str:
        # "postgresql+psycopg" = use PostgreSQL through the psycopg (v3) driver
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()
