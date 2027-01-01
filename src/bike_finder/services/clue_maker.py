"""Turns every new reading into the clues for all stations.

Keeps the last seven days in memory. After a restart it reads them back from the recorder's files,
and gets the last minutes from Kafka.
"""

from datetime import UTC, datetime, timedelta

import pandas as pd
import pyarrow as pa

from bike_finder.config import CLUES, FRESH, READINGS
from bike_finder.history import KEEP, History
from bike_finder.messages import pack, unpack
from bike_finder.services.common import WORK, Service, start_from
from bike_finder.store import Store


def main() -> None:
    service = Service("clue_maker")
    store = Store(service.settings.database)
    producer = service.producer()

    while service.running and store.stations().empty:
        service.log.info("waiting for the first list of stations")
        service.sleep(2)
    stations = store.stations()
    history = History(stations)
    history.load(service.settings.readings_folder, datetime.now(UTC))
    service.log.info("remembered %d readings from the files", len(history.times))

    consumer = service.consumer()
    start_from(consumer, READINGS, history.times[-1] if history.times else datetime.now(UTC) - KEEP)
    try:
        for message in service.messages(consumer):
            table, time, _ = unpack(message.value())
            if not set(table["station_id"].to_pylist()) <= set(history.stations.index):
                history.set_stations(store.stations())
            if not history.add(time, table) or is_old(time):
                continue
            with WORK.labels(service.name).time():
                clues = history.clues_now()
                days = (history.times[-1] - history.times[0]) / timedelta(days=1)
                producer.produce(CLUES, pack(to_message(clues), time))
                producer.flush(20)
            service.alive(time, stations=len(clues), clues=clues.shape[1], days=round(days, 2))
    finally:
        consumer.close()
        store.close()


def to_message(clues: pd.DataFrame) -> pa.Table:
    """The station id becomes a normal column, because Kafka messages have no index."""
    return pa.Table.from_pandas(clues.rename_axis("station_id").reset_index(), preserve_index=False)


def from_message(table: pa.Table) -> pd.DataFrame:
    return table.to_pandas().set_index("station_id")


def is_old(time: datetime) -> bool:
    return datetime.now(UTC) - time > timedelta(minutes=FRESH)


if __name__ == "__main__":
    main()
