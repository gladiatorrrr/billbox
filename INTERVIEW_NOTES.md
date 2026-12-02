# BillBox — interview notes

Ten questions an interviewer is likely to ask about this project, with short answers.

**1. Walk me through the architecture.**
A React dashboard calls a FastAPI **subscription-service** (PostgreSQL via SQLAlchemy + Alembic). Two daily
APScheduler jobs publish events to Kafka: reminders (7/3/1 days before renewal) to `renewal-reminders`,
and payment/ended events to `billing-events`. A separate **notification-service** consumer group reads both
topics, dedups by `event_id` in Redis, and sends emails over SMTP (Mailpit locally). Email links point back
to the API with signed tokens. Everything runs with `docker compose up --build`.

**2. Why Kafka and not just calling the email service directly (or a simple queue)?**
Decoupling and durability. The API only records "this happened", so a slow or down email service can't
break it, and events are retained so the consumer catches up after downtime. Partitions keyed by `user_id`
give per-user ordering plus parallelism, consumer groups scale horizontally, and new consumers (SMS,
analytics) can replay the same stream without producer changes. A plain queue deletes messages once read;
Kafka keeps them, so multiple independent readers and replay are possible.

**3. What delivery guarantee do you have, and how do you avoid duplicate emails?**
At-least-once: offsets are committed manually *after* handling, so a crash means re-delivery, never loss.
Duplicates are handled by an idempotent consumer: deterministic event ids (`subscriptionId-renewalDate-tier`)
plus Redis. `SET notified:<id> processing:<token> NX EX 120` takes a lock, success stores `sent` for 30 days,
failure releases the lock (a Lua compare-and-delete, so we only delete our own lock). The only remaining gap is a
crash between SMTP accepting the mail and marking it sent; true exactly-once isn't possible with SMTP.

**4. Why mark "processing" first instead of just "sent"?**
Mark `sent` *before* sending and a failed send is never retried (lost email). Mark it only *after* with no lock,
and two consumers handling the same event during a rebalance can both send. A short TTL lock solves both:
one sender at a time, auto-expiry if the worker crashes, release on failure.

**5. What happens to a message that can never be processed?**
It goes to a dead-letter topic named after its source (`billing-events-dlq`) with the **original bytes and key**,
plus headers (`dlq.error_type` MALFORMED/SEND_FAILED, error text, original partition/offset). Then the offset is
committed, so one poison message doesn't block the partition. Sends are retried 4 times (1/2/4 s backoff) before
dead-lettering; malformed JSON goes straight to the DLQ. If writing to the DLQ itself fails, we don't commit.

**6. How do the email links work securely without the user logging in?**
itsdangerous `URLSafeTimedSerializer` signs `{subscription_id, action, renewal_date}` with a server secret
(HMAC). The payload is readable but can't be changed without invalidating the signature. A different salt per
action means a confirm token fails on the cancel endpoint. It expires after the renewal day and only matches
the subscription's current renewal date. GET only renders a confirmation page; the change happens on POST,
because email security scanners auto-open links. Actions are idempotent ("Already confirmed").

**7. How do you make sure a customer is never charged twice?**
Three layers. (1) State changes: renewing moves `renewal_date` forward, so a rerun doesn't select it again.
(2) Each subscription is locked with `SELECT … FOR UPDATE` and re-checked, so concurrent runs serialize.
(3) A database `UNIQUE (subscription_id, period_start)` constraint, so even buggy code can't insert a second payment
for the same period; the job catches `IntegrityError`, rolls back, and reports SKIPPED. Each subscription is
one transaction (payment + status change together). Tests cover rerun and the constraint path.

**8. What's the "dual-write problem" here and how would you fix it?**
The job writes to PostgreSQL and publishes to Kafka, two systems with no shared transaction. For renewals we
commit first, then publish (never send a receipt for an unsaved payment), so a crash in between can lose the
receipt event. For reminders we publish first and mark only Kafka-confirmed events, which risks duplicates
(Redis dedup catches them). The proper fix is the **transactional outbox**: insert the event into an `outbox`
table in the same DB transaction, and have a relay or Debezium (CDC) publish it to Kafka with retries.

**9. What would break if you ran 3 replicas of subscription-service?**
Each replica has its own APScheduler, so the daily jobs run 3 times. Thanks to idempotency (row locks, the unique
constraint, the tier rule, event-id dedup) that means wasted work and possible duplicate events, not double charges,
but it's still wrong. Fix: a single scheduler via a leader lock (`pg_advisory_lock`), a dedicated worker
deployment, or an external scheduler (Kubernetes CronJob). Startup migrations should also move to a one-off job.
The API itself is stateless and scales fine.

**10. Why KRaft, why `<= today`, and how did you test all this?**
KRaft: Kafka 4 stores its metadata in an internal Raft quorum, so there's no ZooKeeper ensemble to deploy
or secure. `renewal_date <= today` means a missed night is caught up instead of skipped; the reminder job
similarly sends the most recent missed tier, keeping the same event id. Tests: 59 pytest tests for the API,
jobs and tokens run against a real PostgreSQL test database (created and migrated with Alembic), with a fake
Kafka producer. Notification tests use fakeredis (and optionally a real Redis), fake Kafka messages and a fake
email sender. GitHub Actions runs them plus ruff, the frontend build and `docker compose build` on every push.
