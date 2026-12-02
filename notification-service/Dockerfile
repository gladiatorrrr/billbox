# notification-service image: the Kafka consumer worker (no web server).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .

RUN useradd --create-home --uid 10001 appuser
USER appuser

# Python is process 1 -> receives SIGTERM on `docker stop`; main.py's handler finishes
# the current message, commits, and leaves the consumer group cleanly.
CMD ["python", "-m", "app.main"]
