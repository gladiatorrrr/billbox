"""
Print every message in a Kafka topic, from the very beginning, with its partition, offset and key.

Run from the billbox/ folder:
    python scripts/read_topic.py                       # reads "renewal-reminders", stops at the end
    python scripts/read_topic.py --follow              # keep waiting for new messages (Ctrl+C to stop)
    python scripts/read_topic.py some-other-topic

It reads directly from each partition (assign) instead of joining a consumer group,
so it never "uses up" messages: you can run it as many times as you like.
"""

import argparse
import json
import os
import sys
from pathlib import Path

from confluent_kafka import OFFSET_BEGINNING, Consumer, TopicPartition
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def main(default_topic: str = "renewal-reminders") -> int:
    parser = argparse.ArgumentParser(description="Print all messages in a Kafka topic.")
    parser.add_argument("topic", nargs="?", default=default_topic)
    parser.add_argument("--follow", action="store_true", help="keep waiting for new messages")
    args = parser.parse_args()

    consumer = Consumer({
        "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
        "group.id": "read-topic-script",   # required by the library; we don't commit offsets
        "enable.auto.commit": False,
    })

    # Ask Kafka which partitions the topic has
    metadata = consumer.list_topics(args.topic, timeout=10)
    topic_meta = metadata.topics.get(args.topic)
    if topic_meta is None or topic_meta.error is not None:
        print(f"Topic '{args.topic}' does not exist (yet). Start subscription-service once to create it.")
        return 1
    partition_ids = sorted(topic_meta.partitions)

    # Where does each partition end right now? (the "high watermark" = next offset to be written)
    end_offsets = {
        p: consumer.get_watermark_offsets(TopicPartition(args.topic, p), timeout=10)[1]
        for p in partition_ids
    }
    print(f"Topic '{args.topic}': {len(partition_ids)} partitions, messages per partition: {end_offsets}\n")

    # Read every partition starting at its first message
    consumer.assign([TopicPartition(args.topic, p, OFFSET_BEGINNING) for p in partition_ids])
    unfinished = {p for p, end in end_offsets.items() if end > 0}

    count = 0
    try:
        while unfinished or args.follow:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                print(f"Error: {msg.error()}")
                continue

            count += 1
            key = msg.key().decode() if msg.key() else None
            print(f"--- partition={msg.partition()}  offset={msg.offset()}  key={key}")
            # Headers = extra key/value labels on a message (the DLQ stores the error reason here)
            for name, value in msg.headers() or []:
                print(f"    header {name}: {value.decode('utf-8', errors='replace') if value else value}")
            try:
                print(json.dumps(json.loads(msg.value()), indent=2))
            except ValueError:
                print(msg.value())

            if msg.offset() + 1 >= end_offsets.get(msg.partition(), 0):
                unfinished.discard(msg.partition())
    except KeyboardInterrupt:
        pass
    finally:
        consumer.close()

    print(f"\n{count} message(s) read.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
