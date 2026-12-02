"""
consumer.py — the Kafka consumer loop.

    while not stopping:
        msg = poll()                  # 1. ask Kafka for the next message (wait up to 1 s)
        outcome = handle_message(msg) # 2. validate -> dedup -> send email (or DLQ)
        commit(msg)                   # 3. tell Kafka "done up to here" — ONLY after step 2 finished

If step 2 hits an unexpected problem (Redis down, DLQ unreachable...), we do NOT commit.
We wait 5 s and rewind (seek) to the same message, so it is tried again.

Key words:
    partition  -> the topic is split into 3 partitions (0, 1, 2), like 3 separate queues
    offset     -> a message's position number inside its partition (0, 1, 2, ...)
    commit     -> saving "this group has finished partition P up to offset X" in Kafka,
                  so after a restart we continue from there instead of starting over
    rebalance  -> Kafka re-dividing partitions between running copies of this service
"""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime

from confluent_kafka import Consumer, KafkaError, KafkaException, Message, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic
from pydantic import ValidationError

from app import dedup
from app.config import settings
from app.email_sender import EmailSendError, render_email, send_with_retry
from app.events import parse_event

logger = logging.getLogger(__name__)

# Possible results of handling one message (all of them get committed)
SENT = "SENT"                    # email sent
DUPLICATE = "DUPLICATE"          # already emailed before -> skipped
DEAD_LETTERED = "DEAD_LETTERED"  # couldn't handle it -> copied to the dead-letter topic


# ---------------------------------------------------------------------------
# Startup helpers
# ---------------------------------------------------------------------------
def source_topics() -> list[str]:
    """The topics we read from (Step 6: two of them)."""
    return [settings.reminder_topic, settings.billing_topic]


def dlq_topic_for(topic: str) -> str:
    """Each source topic has its own dead-letter topic: billing-events -> billing-events-dlq."""
    return f"{topic}{settings.dlq_suffix}"


def ensure_topics() -> None:
    """Create both source topics and their dead-letter topics if they don't exist yet."""
    # AdminClient = a Kafka client for management tasks (create/delete topics), not messages
    admin = AdminClient({"bootstrap.servers": settings.kafka_bootstrap_servers})
    wanted = source_topics() + [dlq_topic_for(t) for t in source_topics()]

    # replication_factor=1 because we only have ONE Kafka broker (one copy of the data)
    futures = admin.create_topics(
        [NewTopic(name, num_partitions=settings.reminder_topic_partitions, replication_factor=1) for name in wanted]
    )
    # create_topics() returns a "future" per topic = a result that arrives later.
    # .result() waits for Kafka's answer.
    for name, future in futures.items():
        try:
            future.result(timeout=15)
            logger.info("Created topic '%s'", name)
        except KafkaException as e:
            # "Already exists" is fine (normal on every start after the first). Anything else is a real error.
            if e.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise


# Rebalance callbacks: Kafka calls these when this consumer gets or loses partitions
# (when a copy of the service starts or stops). Only logging here, so you can watch it.
# They run inside consumer.poll(), on our own thread.
def _on_assign(consumer: Consumer, partitions: list[TopicPartition]) -> None:
    logger.info("REBALANCE: partitions ASSIGNED to me: %s", [f"{p.topic}[{p.partition}]" for p in partitions])


def _on_revoke(consumer: Consumer, partitions: list[TopicPartition]) -> None:
    logger.info("REBALANCE: partitions REVOKED from me: %s", [f"{p.topic}[{p.partition}]" for p in partitions])


# ---------------------------------------------------------------------------
# Dead-letter topic
# ---------------------------------------------------------------------------
def send_to_dlq(producer: Producer, msg: Message, error_type: str, reason: str) -> None:
    """Copy the ORIGINAL message (same key, same bytes) to the DLQ, with the error in headers.

    Waits for Kafka to confirm. Raises if it can't — then the caller must NOT commit,
    otherwise the message would be lost.

    Why keep the original bytes untouched? So it can be "replayed" later by simply
    publishing the same bytes back to the main topic once the problem is fixed.
    """
    # Headers = small key/value labels attached to a Kafka message, separate from the body.
    # They're shown by scripts/read_dlq.py.
    headers = [
        ("dlq.error_type", error_type),            # MALFORMED or SEND_FAILED
        ("dlq.error", reason[:2000]),              # the reason, cut to 2000 chars max
        ("dlq.original_topic", msg.topic()),
        ("dlq.original_partition", str(msg.partition())),
        ("dlq.original_offset", str(msg.offset())),
        ("dlq.failed_at", datetime.now(UTC).isoformat()),
    ]
    # The delivery callback below writes Kafka's answer here, so we can check it after flush()
    result: dict = {}

    def on_delivery(err, _msg):
        result["error"] = err  # None = stored OK, otherwise a KafkaError

    # Failed billing events go to billing-events-dlq, failed reminders to renewal-reminders-dlq
    producer.produce(
        dlq_topic_for(msg.topic()), key=msg.key(), value=msg.value(), headers=headers, on_delivery=on_delivery
    )
    producer.flush(10)  # wait up to 10 s; the on_delivery callback runs inside flush()

    if "error" not in result:
        raise RuntimeError("DLQ publish timed out")       # no answer at all within 10 s
    if result["error"] is not None:
        raise RuntimeError(f"DLQ publish failed: {result['error']}")  # Kafka said no


# ---------------------------------------------------------------------------
# Handling one message
# ---------------------------------------------------------------------------
def handle_message(msg: Message, producer: Producer) -> str:
    """Validate -> dedup -> send. Returns SENT, DUPLICATE or DEAD_LETTERED.

    Any OTHER exception (Redis down, DLQ unreachable...) is NOT caught here:
    it goes up to run(), which rewinds and retries the message.
    """
    # Text prefix for our log lines, e.g. "[billing-events p1 offset 4 key=2]"
    where = f"[{msg.topic()} p{msg.partition()} offset {msg.offset()} key={_key_text(msg)}]"

    # 1) Is it valid JSON with all the fields we need? If not, retrying won't help -> DLQ.
    try:
        # bytes -> JSON -> the right checked event class (chosen by its "event_type"), in one step.
        # Unknown event_type -> ValidationError -> DLQ.
        # (`or b""` turns an empty/None message body into empty bytes, which fails validation)
        event = parse_event(msg.value() or b"")
    except ValidationError as e:
        # One short line per problem, e.g. "user_email: value is not a valid email address"
        reason = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'message'}: {err['msg']}" for err in e.errors())
        send_to_dlq(producer, msg, "MALFORMED", reason)
        logger.warning("%s event_id=? MALFORMED -> sent to DLQ (%d error(s))", where, e.error_count())
        return DEAD_LETTERED

    where += f" {event.event_type} event_id={event.event_id}"

    # 2) Build the email BEFORE taking the lock (a template bug is not a "send" failure).
    #    render_email picks the template by event type: reminder / receipt / ended.
    subject, text, html = render_email(event)

    # 3) Dedup: become the only worker allowed to send this event, or learn it's already sent.
    token = dedup.acquire(event.event_id)
    if token is None:
        logger.info("%s DUPLICATE -> already emailed, skipping", where)
        return DUPLICATE

    # 4) Send (with retries). Success -> mark "sent". Failure -> release lock + DLQ.
    try:
        attempts = send_with_retry(event.user_email, subject, text, html)
    except EmailSendError as e:
        dedup.release(event.event_id, token)              # free the lock so it can be retried later
        send_to_dlq(producer, msg, "SEND_FAILED", str(e))
        logger.error("%s SEND FAILED -> sent to DLQ: %s", where, e)
        return DEAD_LETTERED

    # Email accepted by the SMTP server -> remember it for 30 days.
    # (If we crashed exactly here, before mark_sent, the email could be sent twice
    #  after a restart — a tiny window that SMTP gives us no way to close.)
    dedup.mark_sent(event.event_id)
    logger.info("%s SENT to %s: '%s' (attempt %d)", where, event.user_email, subject, attempts)
    return SENT


def _key_text(msg: Message) -> str | None:
    """Message key as text for logging (keys are bytes, e.g. b"2" -> "2")."""
    return msg.key().decode("utf-8", errors="replace") if msg.key() else None


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------
def run(stop_requested: Callable[[], bool]) -> None:
    """Consume until stop_requested() returns True (set by Ctrl+C in main.py)."""
    consumer = Consumer({
        "bootstrap.servers": settings.kafka_bootstrap_servers,
        # Every copy of this service uses the same group id -> they share the partitions
        "group.id": settings.consumer_group,
        # A brand-new group (no committed offset yet) starts from the OLDEST message.
        # ("latest" would skip everything published before the first start.)
        "auto.offset.reset": "earliest",
        # We commit ourselves, only after a message is fully handled
        "enable.auto.commit": False,
    })
    # Used only for the dead-letter topic
    dlq_producer = Producer({
        "bootstrap.servers": settings.kafka_bootstrap_servers,
        "acks": "all",                 # Kafka confirms only once the message is safely stored
        "enable.idempotence": True,    # a network retry can't create a duplicate copy
    })

    # subscribe() = "I'm part of this group, give me a share of these topics' partitions".
    # With 2 topics x 3 partitions there are 6 partitions to share between running copies.
    # poll() returns messages from either topic; msg.topic() tells us which.
    # Kafka decides WHICH partitions (the rebalance), and tells us via _on_assign.
    consumer.subscribe(source_topics(), on_assign=_on_assign, on_revoke=_on_revoke)
    logger.info("Consuming %s as group '%s'. Press Ctrl+C to stop.", source_topics(), settings.consumer_group)

    try:
        while not stop_requested():
            # poll() waits up to 1 s. It also runs the rebalance callbacks above,
            # and keeps us in the group (if we stopped calling poll() for too long,
            # Kafka would assume we're stuck and give our partitions to another copy).
            msg = consumer.poll(1.0)
            if msg is None:
                continue  # nothing new in the last second -> loop again (and check stop flag)
            if msg.error():
                logger.error("Kafka error: %s", msg.error())
                continue

            try:
                handle_message(msg, dlq_producer)
            except Exception:
                # Something unexpected (Redis down, DLQ unreachable...). Don't commit:
                # rewind to this same message and try again in 5 s.
                # logger.exception also prints the full error traceback.
                logger.exception(
                    "Could not handle partition %d offset %d, retrying in 5 s", msg.partition(), msg.offset()
                )
                time.sleep(5)
                # seek() = "next poll(), give me this offset again" (rewind)
                consumer.seek(TopicPartition(msg.topic(), msg.partition(), msg.offset()))
                continue

            # Fully handled -> commit. Kafka stores offset+1 = "next message to read" for this group.
            # asynchronous=False -> wait until Kafka confirms the commit.
            try:
                consumer.commit(message=msg, asynchronous=False)
            except KafkaException as e:
                # e.g. the partition was just moved to another copy. The message will be
                # delivered again there, and Redis dedup stops a second email.
                logger.warning("Commit failed for partition %d offset %d: %s", msg.partition(), msg.offset(), e)
    finally:
        # `finally` runs however the loop ends: normal stop, Ctrl+C twice, or a crash.
        # close() leaves the group right away, so other copies take over our partitions immediately
        consumer.close()
        dlq_producer.flush(5)  # make sure any DLQ message still queued gets sent
        logger.info("Consumer closed")
