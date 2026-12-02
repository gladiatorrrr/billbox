# subscription-service image: FastAPI app + Alembic migrations + daily jobs.
FROM python:3.14-slim

# Don't write .pyc files; print logs immediately (no buffering); keep pip quiet and small
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies FIRST (separate layer): Docker reuses this cached layer
# on rebuilds as long as requirements.txt didn't change -> much faster builds.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Then copy the code (changes often)
COPY . .

# Don't run as root inside the container
RUN chmod +x docker-entrypoint.sh && useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8001
# migrate -> seed -> start uvicorn (see docker-entrypoint.sh)
CMD ["./docker-entrypoint.sh"]
