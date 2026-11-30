from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# billbox/.env  (two folders up from this file: app/ -> subscription-service/ -> billbox/)
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # Read from the .env file; real environment variables override it.
    # extra="ignore" -> skip .env keys we don't use here (Redis, Kafka...).
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    @property
    def database_url(self) -> str:
        # "postgresql+psycopg" = use PostgreSQL through the psycopg (v3) driver
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()
