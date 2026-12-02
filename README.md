# BillBox

[![CI](https://github.com/gladiatorrrr/billbox/actions/workflows/ci.yml/badge.svg)](https://github.com/gladiatorrrr/billbox/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Apache Kafka](https://img.shields.io/badge/Kafka-4.0%20KRaft-231F20?logo=apachekafka&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

**BillBox is an event-driven subscription management platform.** Users subscribe to a plan from a React
dashboard. A FastAPI service stores subscriptions in PostgreSQL and runs two daily jobs: one publishes
renewal **reminders** (7, 3 and 1 days before) and the other processes **renewals** (simulated payment or
expiry) as events on Kafka. A separate notification worker consumes those events, skips duplicates with
Redis, and emails reminders with signed **Continue / Cancel** links, receipts and "subscription ended"
notices. Every step is built to survive retries, restarts and duplicate messages.

---

## Architecture

```mermaid
flowchart LR
    user([User's browser])
    fe["React dashboard<br/>Vite build · nginx :5173"]
    api["subscription-service<br/>FastAPI :8001<br/>APScheduler: renewals 00:30 · reminders 09:00"]
    pg[("PostgreSQL<br/>users · plans · subscriptions · payments")]
    kafka{{"Kafka (KRaft)<br/>renewal-reminders · billing-events<br/>3 partitions, key = user_id"}}
    ns["notification-service<br/>Kafka consumer group"]
    redis[("Redis<br/>notified:&lt;event_id&gt;")]
    mail["Mailpit / SMTP"]
    dlq{{"*-dlq topics"}}

    user -->|uses| fe
    fe -->|REST + CORS| api
    user -->|"Continue / Cancel link (GET page → POST)"| api
    api -->|SQL| pg
    api -->|produce events| kafka
    kafka -->|"poll · manual commit"| ns
    ns -->|dedup lock / sent| redis
    ns -->|SMTP| mail
    ns -->|failed messages| dlq
    mail -->|reminder, receipt, ended emails| user
```

| Component | Folder | Job |
|---|---|---|
| subscription-service | `subscription-service/` | REST API, Alembic migrations, signed action links, daily reminder + renewal jobs, Kafka producer |
| notification-service | `notification-service/` | Consumes `renewal-reminders` + `billing-events`, validates, dedups (Redis), renders Jinja2 emails, retries, DLQ |
| frontend | `frontend/` | React dashboard: plans, my subscriptions, billing history (demo login) |
| Infrastructure | `docker-compose.yml` | PostgreSQL 16, Kafka 4.0 (KRaft, no ZooKeeper), Redis 7, Mailpit |

---

## The flow: reminder → email → Continue / Cancel → renewal

1. **Subscribe.** `POST /subscriptions` stores a subscription with `renewal_date = start + 30 days`, status `ACTIVE`.
2. **Reminder job (09:00 IST).** It finds `ACTIVE`/`REMINDER_SENT` subscriptions whose current reminder tier
   (7 → 3 → 1 days before) hasn't been sent yet, including tiers missed while the app was down.
3. **Signed links.** For each one it builds `confirm_url` and `cancel_url` containing an itsdangerous token
   `{subscription_id, action, renewal_date}` signed with `TOKEN_SECRET`.
4. **Publish.** A `RENEWAL_REMINDER` event goes to the `renewal-reminders` topic with `key = user_id`, so one
   user's events are always ordered on one partition. Only events Kafka **confirms** are marked `REMINDER_SENT`.
5. **Consume.** notification-service polls the event, validates it (Pydantic), takes a Redis lock on
   `notified:<event_id>`, sends the email (retrying after 1 s, 2 s, 4 s), marks it `sent`, and **then** commits
   the Kafka offset.
6. **Click.** The user opens *Yes, continue* (or *Cancel plan*). The GET shows a confirmation page and changes
   nothing. Pressing the button sends a POST that re-verifies the token and sets `CONFIRMED` (or `CANCELLED`).
   Clicking again is harmless ("Already confirmed"). Reminders stop because only `ACTIVE`/`REMINDER_SENT`
   subscriptions get them.
7. **Renewal job (00:30 IST)** for every subscription with `renewal_date <= today`:
   - `CONFIRMED` → `SUCCESS` payment row, renewal date moves forward a cycle, status back to `ACTIVE` → `PAYMENT_SUCCEEDED`
   - `CANCELLED` → `EXPIRED` → `SUBSCRIPTION_ENDED (cancelled)`
   - no reply → `NO_REPLY_POLICY=expire` (default) ends it, `renew` charges it
8. **Billing emails.** The same consumer reads `billing-events` and picks the template by `event_type`:
   a receipt or a "your subscription has ended" email.

---

## Design decisions

| Decision | Why |
|---|---|
| **Kafka between the services** | Decoupling: the API announces facts and doesn't care who listens. If notification-service is down, events wait in Kafka (retained 7 days) and are processed on restart. New consumers (SMS, analytics) can be added without touching the producer. |
| **At-least-once delivery + Redis dedup** | Kafka can deliver a message twice (crash before commit, rebalance, republish). Every event has a deterministic `event_id` built from business data (`1-2026-12-09-7`, `renewal-1-2026-12-09`), so the consumer keeps `notified:<event_id>` in Redis: `SET NX` takes a short processing lock, `sent` is stored for 30 days after success, and the lock is released on failure so a retry is possible. |
| **Manual offset commits** | `enable.auto.commit=false`. The offset is committed only after a message is fully handled (sent, duplicate, or dead-lettered). A crash before the commit means the message is re-read, never lost. Unexpected errors (Redis down) don't commit: the consumer seeks back and retries. |
| **Dead-letter topics** | Malformed events or emails that fail after all retries are copied **unchanged** (same key and bytes) to `<topic>-dlq` with the reason in headers, then committed. One poison message can't block a partition, and nothing is silently dropped (`scripts/read_dlq.py`). |
| **Signed tokens for email links** | Links work without a login but can't be forged. The signature covers the subscription id, action and renewal date; the salt differs per action; the token expires after the renewal day and only matches the current renewal. GET never changes data, because email scanners pre-open links. |
| **Idempotent jobs** | Reminders: the tier rule plus `last_reminder_sent_at` means a rerun sends nothing new. Renewals: changed state means a rerun finds nothing, `SELECT … FOR UPDATE` plus a re-check stops two concurrent runs, and the `UNIQUE (subscription_id, period_start)` constraint makes a double charge impossible even if the code had a bug. |
| **`renewal_date <= today`** | A missed night (app down) is caught up the next run instead of being skipped forever. |
| **Commit to the DB first, then publish (renewals)** | For money, the database is the truth: never send a receipt for a payment that wasn't saved. |
| **Kafka in KRaft mode** | Kafka 4 manages its own metadata with the Raft protocol, so there's no ZooKeeper cluster to run: one container, one config, faster startup. |

### Known limitations

- **Dual write.** Saving to PostgreSQL and publishing to Kafka are two separate systems. If the process dies
  between them, an event can be lost (renewal receipts) or duplicated (reminders; dedup catches it). The fix
  is the **transactional outbox pattern**: write the event to an `outbox` table in the same DB transaction and
  have a relay (or Debezium CDC) publish it.
- **Single scheduler instance.** APScheduler runs inside each API process. Run 3 replicas and the jobs run
  3 times. The jobs are idempotent, so this means wasted work rather than double charges, but production
  should use one scheduler (a leader lock such as `pg_advisory_lock`, or an external cron / K8s CronJob).
  Migrations on startup have the same caveat with many replicas.
- **Demo login.** The dashboard stores a user id in localStorage. There's no password and no API auth.
- **Simulated payments.** No payment gateway; `FAILED` payments and dunning aren't implemented. No proration on plan change.
- **Email "exactly once" isn't possible.** If the worker crashes after SMTP accepted the email but before
  marking it `sent`, the email can go out twice (a tiny window).
- **Single Kafka broker** (replication factor 1). Fine for development, not for production.
- Billing history shows the subscription's **current** plan name (amounts are exact).

---

## Run it (one command)

Requirements: Docker with Compose v2.

```bash
git clone https://github.com/gladiatorrrr/billbox.git && cd billbox
cp .env.example .env          # then set TOKEN_SECRET (and passwords) — see comments in the file
docker compose up --build
```

| URL | What |
|---|---|
| http://localhost:5173 | Dashboard (sign up with any email) |
| http://localhost:8001/docs | API (Swagger) |
| http://localhost:8025 | Mailpit inbox: every email the system sends |

Migrations and plan seeding run automatically when subscription-service starts.

**Try the whole flow without waiting for the scheduler** (dev-only admin endpoints):

```bash
curl -X PATCH localhost:8001/admin/subscriptions/1/renewal-date -H 'Content-Type: application/json' -d '{"days_from_today":7}'
curl -X POST  localhost:8001/admin/run-reminders     # → reminder email in Mailpit → click Continue
curl -X PATCH localhost:8001/admin/subscriptions/1/renewal-date -H 'Content-Type: application/json' -d '{"days_from_today":0}'
curl -X POST  localhost:8001/admin/run-renewals      # → payment + receipt email
```

Stop with `docker compose down` (data kept) or `docker compose down -v` (wipe everything).
For local development without Docker for the apps, see each service's commands in
[`frontend/README.md`](frontend/README.md) and the step notes in this repo's history.

## Test it

```bash
# subscription-service (needs the Postgres container: docker compose up -d postgres)
cd subscription-service && pip install -r requirements.txt -r requirements-dev.txt && pytest

# notification-service (no services needed: uses fakeredis)
cd notification-service && pip install -r requirements.txt -r requirements-dev.txt && pytest
TEST_REAL_REDIS=1 pytest     # also run the dedup tests against the real Redis (database 15)

# lint + frontend build
ruff check .
cd frontend && npm ci && npm run build
```

GitHub Actions (`.github/workflows/ci.yml`) runs all of the above on every push and pull request, with
PostgreSQL and Redis service containers, plus a `docker compose build`.

## Screenshots

| Dashboard | Billing | Reminder email | Continue page |
|---|---|---|---|
| ![My subscriptions](docs/screenshots/subscriptions.png) | ![Billing history](docs/screenshots/billing.png) | ![Reminder email](docs/screenshots/reminder-email.png) | ![Continue page](docs/screenshots/continue.png) |

*(Placeholders: add PNGs to `docs/screenshots/`.)*

## Project structure

```
billbox/
├── docker-compose.yml          infra + 3 app services, healthchecks, depends_on
├── .env.example                every setting, documented
├── subscription-service/       FastAPI · SQLAlchemy 2 · Alembic · APScheduler · confluent-kafka
│   ├── app/{routers,jobs,templates}  api, reminder/renewal jobs, action pages
│   ├── alembic/versions/       3 migrations
│   └── tests/                  59 tests (API, jobs, tokens)
├── notification-service/       confluent-kafka consumer · redis-py · Jinja2 · smtplib
│   ├── app/templates/          reminder / receipt / ended (HTML + text)
│   └── tests/                  dedup + handle_message tests
├── frontend/                   React 19 · React Router 7 · Vite
├── scripts/                    check_infra.py, read_topic.py, read_dlq.py
└── .github/workflows/ci.yml
```

See also [`INTERVIEW_NOTES.md`](INTERVIEW_NOTES.md).
