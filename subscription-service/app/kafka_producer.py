"""
kafka_producer.py — one shared Kafka producer for the whole app.

Life cycle (wired up in main.py's lifespan):
    startup:   ensure_topic()  -> create "renewal-reminders" if it doesn't exist
               start_producer() -> create the Producer once
    running:   publish(...)    -> queue a message (fast, doesn't wait for Kafka)
               flush()         -> wait until queued messages are delivered
    shutdown:  stop_producer() -> deliver anything still queued, then drop the producer

Why one shared producer? Creating a Producer opens network connections to Kafka
and starts background threads. Doing that per message would be very slow.
confluent-kafka's Producer is thread-safe, so the scheduler thread and the
HTTP request threads can all use the same one.
"""

import json
import logging
from collections.abc import Callable

from confluent_kafka import KafkaError, KafkaException, Message, Producer
from confluent_kafka.admin import AdminClient, NewTopic

from app.config import settings

logger = logging.getLogger(__name__)

# The single producer instance. None until start_producer() runs.
_producer: Producer | None = None


def ensure_topic(name: str = settings.reminder_topic, partitions: int = settings.reminder_topic_partitions) -> None:
    """Create the topic if it doesn't exist yet. Safe to call on every startup."""
    admin = AdminClient({"bootstrap.servers": settings.kafka_bootstrap_servers})

    # replication_factor=1 because we only have ONE broker (one copy is all we can store).
    # In production with 3+ brokers you'd use 3, so data survives a broker dying.
    futures = admin.create_topics([NewTopic(name, num_partitions=partitions, replication_factor=1)])

    try:
        futures[name].result(timeout=15)  # wait for Kafka's answer
        logger.info("Created Kafka topic '%s' with %d partitions", name, partitions)
    except KafkaException as e:
        if e.args[0].code() == KafkaError.TOPIC_ALREADY_EXISTS:
            logger.info("Kafka topic '%s' already exists", name)
        else:
            raise
    except TimeoutError:
        raise RuntimeError(
            f"Could not reach Kafka at {settings.kafka_bootstrap_servers}. "
            "Is it running? (cd billbox && docker compose up -d kafka)"
        ) from None


def start_producer() -> None:
    """Create the shared producer. Called once at app startup."""
    global _producer
    _producer = Producer({
        "bootstrap.servers": settings.kafka_bootstrap_servers,
        "client.id": "subscription-service",
        # acks=all -> Kafka only confirms a message once it is safely stored
        "acks": "all",
        # If a send is retried after a network hiccup, Kafka drops the duplicate copy
        "enable.idempotence": True,
    })
    logger.info("Kafka producer started (%s)", settings.kafka_bootstrap_servers)


def _get_producer() -> Producer:
    if _producer is None:
        raise RuntimeError("Kafka producer not started. start_producer() runs in main.py's lifespan.")
    return _producer


def publish(
    topic: str,
    key: str,
    event: dict,
    on_result: Callable[[str, bool], None] | None = None,
) -> None:
    """Queue one JSON event for sending.

    produce() does NOT wait for Kafka. It puts the message in an in-memory queue,
    and a background thread sends it. Kafka's answer arrives later, in the
    delivery callback below — which only runs during poll() or flush().

    on_result(event_id, ok) is optional: lets the caller learn whether delivery worked.
    """
    producer = _get_producer()

    # The delivery callback: librdkafka calls this once per message with
    # err=None (delivered) or err=<KafkaError> (failed after all retries).
    def delivery_report(err: KafkaError | None, msg: Message) -> None:
        if err is not None:
            logger.error("Delivery FAILED for event %s: %s", event["event_id"], err)
        else:
            logger.info(
                "Delivered event %s to %s [partition %d] at offset %d",
                event["event_id"], msg.topic(), msg.partition(), msg.offset(),
            )
        if on_result is not None:
            on_result(event["event_id"], err is None)

    producer.produce(
        topic,
        key=key.encode("utf-8"),                    # Kafka keys/values are bytes
        value=json.dumps(event).encode("utf-8"),
        on_delivery=delivery_report,
    )
    # poll(0) = "run callbacks for any messages that finished meanwhile", without waiting.
    producer.poll(0)


def flush(timeout: float = 10.0) -> int:
    """Block until every queued message is delivered (or timeout).

    Returns how many messages are STILL undelivered (0 = everything got an answer).
    Delivery callbacks run inside this call.
    """
    return _get_producer().flush(timeout)


def stop_producer() -> None:
    """Deliver anything still queued, then discard the producer. Called at app shutdown."""
    global _producer
    if _producer is None:
        return
    remaining = _producer.flush(10)
    if remaining:
        logger.warning("%d Kafka message(s) were not delivered before shutdown", remaining)
    _producer = None
    logger.info("Kafka producer stopped")
