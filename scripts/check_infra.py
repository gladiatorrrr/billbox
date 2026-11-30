"""
Quick health check for BillBox infrastructure.

Connects to PostgreSQL, Redis and Kafka (from your laptop) and prints OK/FAIL for each.
Run from the billbox/ folder:   python scripts/check_infra.py
"""

import os
import sys
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv

# Load billbox/.env (one folder up from this script)
load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def check_postgres() -> None:
    import psycopg

    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
        connect_timeout=5,
    ) as conn:
        version = conn.execute("SELECT version()").fetchone()[0]
    print(f"     {version.split(',')[0]}")


def check_redis() -> None:
    import redis

    r = redis.Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        password=os.environ["REDIS_PASSWORD"],
        socket_timeout=5,
    )
    r.set("billbox:check", "hello", ex=30)  # ex=30 -> key auto-deletes after 30s
    assert r.get("billbox:check") == b"hello", "value read back did not match"
    print(f"     Redis {r.info('server')['redis_version']}, SET/GET works")


def check_kafka() -> None:
    from confluent_kafka import Consumer, KafkaException, Producer
    from confluent_kafka.admin import AdminClient, NewTopic

    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    topic = "test"

    # 1) Make sure the topic exists (ignore "already exists")
    admin = AdminClient({"bootstrap.servers": bootstrap})
    futures = admin.create_topics([NewTopic(topic, num_partitions=1, replication_factor=1)])
    try:
        futures[topic].result(timeout=10)
    except KafkaException as e:
        if "TOPIC_ALREADY_EXISTS" not in str(e):
            raise

    # 2) Produce one message with a unique value so we can recognise it
    marker = f"check-{uuid.uuid4()}"
    producer = Producer({"bootstrap.servers": bootstrap})
    delivery_error = []
    producer.produce(topic, value=marker.encode(), callback=lambda err, msg: err and delivery_error.append(err))
    producer.flush(10)
    if delivery_error:
        raise RuntimeError(f"delivery failed: {delivery_error[0]}")

    # 3) Consume until we see our message (new group id => starts from the earliest offset)
    consumer = Consumer({
        "bootstrap.servers": bootstrap,
        "group.id": f"check-infra-{uuid.uuid4()}",
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([topic])
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                raise KafkaException(msg.error())
            if msg.value().decode() == marker:
                print(f"     sent and received '{marker}' on topic '{topic}'")
                return
        raise TimeoutError("message was sent but not received within 20s")
    finally:
        consumer.close()


def main() -> int:
    checks = [("PostgreSQL", check_postgres), ("Redis", check_redis), ("Kafka", check_kafka)]
    failures = 0
    for name, fn in checks:
        try:
            fn()
            print(f"[ OK ] {name}")
        except Exception as e:  # we want to report any failure, whatever it is
            failures += 1
            print(f"[FAIL] {name}: {type(e).__name__}: {e}")
    print("\nAll good!" if failures == 0 else f"\n{failures} check(s) failed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
