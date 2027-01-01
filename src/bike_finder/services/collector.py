"""Fetches the live feed every minute, checks it, and puts it in Kafka."""

import time
from datetime import UTC, datetime

from bike_finder.config import READINGS
from bike_finder.feed import BadReading, fetch, read_stations, read_status
from bike_finder.messages import pack
from bike_finder.services.common import WORK, Service
from bike_finder.store import Store

EVERY = 60  # seconds: the operator updates the feed once a minute
STATIONS_EVERY = 3600


def main() -> None:
    service = Service("collector")
    store = Store(service.settings.database)
    producer = service.producer()
    newest, stations_due = None, 0.0

    while service.running:
        started = time.monotonic()
        try:
            if started >= stations_due:
                store.save_stations(
                    read_stations(fetch(f"{service.settings.feed}/station_information.json"))
                )
                stations_due = started + STATIONS_EVERY
            with WORK.labels(service.name).time():
                answer = fetch(f"{service.settings.feed}/station_status.json")
                reading_time, table = read_status(answer, datetime.now(UTC))
                if newest is None or reading_time > newest:
                    producer.produce(READINGS, pack(table, reading_time))
                    if producer.flush(20):
                        raise TimeoutError("Kafka did not take the reading")
                    newest = reading_time
                    service.alive(reading_time, stations=len(table), bikes=sum_of(table, "bikes"))
        except BadReading as problem:
            service.problem("bad reading", problem)
        except (OSError, TimeoutError, KeyError, ValueError) as problem:
            # The feed is away or odd. The next minute is a new chance.
            service.problem("feed", repr(problem))
        service.sleep(EVERY - (time.monotonic() - started))
    producer.flush(10)
    store.close()


def sum_of(table, column: str) -> int:
    return int(table[column].to_numpy().astype("int64").sum())


if __name__ == "__main__":
    main()
