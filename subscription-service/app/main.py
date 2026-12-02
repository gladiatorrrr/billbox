"""
main.py — the entry point of the subscription-service.

This file:
  1. creates the FastAPI application object (`app`)
  2. plugs in the routers (the files in app/routers/ that hold the endpoints)
  3. changes how invalid input errors are returned (400 instead of 422)
  4. adds a simple /health endpoint
  5. starts/stops the Kafka producer and the daily scheduler (the "lifespan")

How it gets started:
    uvicorn app.main:app --reload --port 8001
             │        │
             │        └── the variable named `app` inside that file
             └── the file app/main.py (written as a Python module path)

uvicorn is the web server: it listens on port 8001, receives HTTP requests,
and hands each one to this `app`. --reload restarts it whenever you save a file.
"""

import logging
from contextlib import asynccontextmanager

# FastAPI -> the main application class
# Request -> represents an incoming HTTP request (needed by the error handler below)
# status  -> named HTTP status codes, e.g. status.HTTP_400_BAD_REQUEST instead of just 400
from fastapi import FastAPI, Request, status

# Converts things that aren't directly JSON-friendly (dates, exceptions...) into JSON-safe data
from fastapi.encoders import jsonable_encoder

# The error FastAPI raises when the request doesn't match our schemas
from fastapi.exceptions import RequestValidationError

# CORS = lets a web page served from ANOTHER origin (the React app on :5173) call this API
from fastapi.middleware.cors import CORSMiddleware

# A response we build ourselves: we choose the status code and the JSON body
from fastapi.responses import JSONResponse

from app import kafka_producer
from app.config import settings

# Our router modules (app/routers/users.py, plans.py, subscriptions.py, actions.py, admin.py)
from app.routers import actions, admin, plans, subscriptions, users
from app.scheduler import start_scheduler, stop_scheduler

# Show INFO-level log messages from our code (producer deliveries, job summaries...)
# in the terminal, with a timestamp and the module name.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")


# ---------------------------------------------------------------------------
# 0. Lifespan: code that runs once at startup and once at shutdown
# ---------------------------------------------------------------------------
# Everything BEFORE `yield` runs when the server starts (before any request is handled).
# Everything AFTER `yield` runs when the server stops (Ctrl+C, or --reload restarting).
@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- startup ---
    kafka_producer.ensure_topic()      # create "renewal-reminders" (3 partitions) if missing
    kafka_producer.ensure_topic(settings.billing_topic)   # and "billing-events" (Step 6)
    kafka_producer.start_producer()    # one shared producer for the whole app
    start_scheduler()                  # daily jobs: renewals 00:30, reminders 09:00 (Asia/Kolkata)

    yield                              # the app runs and serves requests here

    # --- shutdown (reverse order: stop the job first, then the producer it uses) ---
    stop_scheduler()
    kafka_producer.stop_producer()     # flush: deliver anything still queued


# ---------------------------------------------------------------------------
# 1. Create the app
# ---------------------------------------------------------------------------
# title and version are shown at the top of the Swagger page: http://localhost:8001/docs
# lifespan=lifespan -> tell FastAPI to run the startup/shutdown code above
app = FastAPI(title="BillBox Subscription Service", version="0.1.0", lifespan=lifespan)

# CORS (Step 7). Browsers block a page on http://localhost:5173 from reading responses
# from http://localhost:8001 unless THIS server says that origin is allowed.
# The middleware adds the "Access-Control-Allow-Origin" header for listed origins only,
# and answers the browser's "preflight" OPTIONS requests.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type"],
)


# ---------------------------------------------------------------------------
# 2. Plug in the routers
# ---------------------------------------------------------------------------
# Each router is a group of related endpoints with its own URL prefix:
#   users.router         -> /users, /users/{id}, /users/{id}/subscriptions
#   plans.router         -> /plans
#   subscriptions.router -> /subscriptions, /subscriptions/{id}, .../plan, .../cancel
# Without include_router, those endpoints would exist in code but not be reachable.
app.include_router(users.router)
app.include_router(plans.router)
app.include_router(subscriptions.router)
# /actions/confirm and /actions/cancel: the Continue / Cancel links in reminder emails
app.include_router(actions.router)

# /admin/... endpoints (run the reminder job now, move renewal dates) are for testing.
# They're only added when APP_ENV=dev, so they don't exist in production.
if settings.app_env == "dev":
    app.include_router(admin.router)


# ---------------------------------------------------------------------------
# 3. Invalid input -> 400 Bad Request
# ---------------------------------------------------------------------------
# When a request doesn't match our schemas (bad email, "user_id": "abc",
# missing field, /users/abc ...), FastAPI raises RequestValidationError.
# By default it answers with 422 "Unprocessable Entity". The project spec
# asks for 400 "bad input", so this handler catches that error and returns 400.
#
# @app.exception_handler(X) means: "whenever error X happens anywhere, call this function".
# exc.errors() is a list describing what was wrong, e.g.
#   [{"loc": ["body", "email"], "msg": "value is not a valid email address", ...}]
@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": jsonable_encoder(exc.errors())},
    )


# ---------------------------------------------------------------------------
# 4. Health check
# ---------------------------------------------------------------------------
# A tiny endpoint that answers "I'm alive". Useful to check the server is running
# (curl http://localhost:8001/health) and, later, for Docker healthchecks.
# tags=["health"] -> groups it under a "health" heading in Swagger.
@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
