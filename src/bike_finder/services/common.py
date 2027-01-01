"""What every service needs: Kafka, a sign of life, numbers for Prometheus, and a clean stop."""

import json
import logging
import os
import signal
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import redis
from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic
from prometheus_client import Counter, Gauge, Histogram, start_http_server

from bike_finder.config import CLUES, READINGS, Settings

HANDLED = Counter("bikes_messages_total", "Messages handled", ["service"])
PROBLEMS = Counter("bikes_problems_total", "Things that went wrong", ["service", "kind"])
WORK = Histogram(
    "bikes_work_seconds",
    "How long one message takes",
    ["service"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
READING_TIME = Gauge("bikes_reading_time_seconds", "Time of the newest reading seen", ["service"])

HOUR = 3600 * 1000
KEEP_MESSAGES = {READINGS: 48 * HOUR, CLUES: 6 * HOUR}


class Service:
    """Starts everything a service needs. `running` turns False when Docker asks it to stop."""

    def __init__(self, name: str, metrics_port: int = 9000):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        self.name = name
        self.log = logging.getLogger(name)
        self.settings = Settings()
        self.redis = redis.Redis.from_url(self.settings.redis)
        self._stop = Event()
        # Kubernetes looks at the age of this file, and restarts a service that got stuck
        beat = os.environ.get("BF_HEARTBEAT")
        self._heartbeat = Path(beat) if beat else None
        if self._heartbeat:
            self._heartbeat.unlink(missing_ok=True)  # it is from before a restart
        for sign in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sign, lambda *_: self._stop.set())
        if metrics_port:
            start_http_server(metrics_port)
        self._make_topics()

    @property
    def running(self) -> bool:
        return not self._stop.is_set()

    def beat(self) -> None:
        """Still going round. Unlike `alive`, this says nothing about real work."""
        if self._heartbeat:
            self._heartbeat.touch()

    def sleep(self, seconds: float) -> None:
        self.beat()
        self._stop.wait(max(0, seconds))

    def _make_topics(self) -> None:
        """One partition each: the readings must stay in order, and one message is a whole city."""
        admin = AdminClient({"bootstrap.servers": self.settings.kafka})
        topics = [
            NewTopic(name, 1, 1, config={"retention.ms": str(keep), "segment.ms": str(HOUR)})
            for name, keep in KEEP_MESSAGES.items()
        ]
        for future in admin.create_topics(topics, operation_timeout=30).values():
            try:
                future.result()
            except KafkaException as problem:
                if problem.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                    raise

    def alive(self, reading: datetime, **facts) -> None:
        """Tells Prometheus and the web app what this service did last."""
        HANDLED.labels(self.name).inc()
        READING_TIME.labels(self.name).set(reading.timestamp())
        note = {"at": datetime.now(UTC).isoformat(), "reading": reading.isoformat(), **facts}
        self.redis.hset("services", self.name, json.dumps(note))

    def problem(self, kind: str, what: Exception | str) -> None:
        PROBLEMS.labels(self.name, kind).inc()
        self.log.warning("%s: %s", kind, what)

    def producer(self) -> Producer:
        # "all" and idempotence: a retry never loses or doubles a message
        return Producer({"bootstrap.servers": self.settings.kafka, "enable.idempotence": True})

    def consumer(self) -> Consumer:
        return Consumer(
            {
                "bootstrap.servers": self.settings.kafka,
                "group.id": self.name,
                "enable.auto.commit": False,  # only after the work is really done
                "auto.offset.reset": "earliest",
            }
        )

    def messages(self, consumer: Consumer):
        """Hands out messages until the service is asked to stop."""
        while self.running:
            self.beat()
            message = consumer.poll(1.0)
            if message is None:
                continue
            if message.error():
                self.problem("kafka", str(message.error()))
                continue
            yield message


def start_from(consumer: Consumer, topic: str, since: datetime | None = None) -> None:
    """Starts at this time, or at the newest message. For services that keep nothing in Kafka."""
    place = TopicPartition(topic, 0)
    first, end = consumer.get_watermark_offsets(place, timeout=30)
    if since is None:
        offset = max(first, end - 1)
    else:
        place.offset = int(since.timestamp() * 1000)
        offset = consumer.offsets_for_times([place], timeout=30)[0].offset
        offset = end if offset < 0 else offset
    consumer.assign([TopicPartition(topic, 0, offset)])
