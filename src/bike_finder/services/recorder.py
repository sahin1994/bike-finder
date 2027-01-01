"""Saves the readings as Parquet files, one for every quarter of an hour (UTC).

It tells Kafka "done" only after a file is safely on disk. After a crash it gets the same readings
again and writes the same file again, so nothing is lost and nothing is double.
"""

from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from confluent_kafka import TopicPartition

from bike_finder.config import READINGS
from bike_finder.messages import unpack
from bike_finder.services.common import WORK, Service


def quarter_of(time: datetime) -> datetime:
    return time.replace(minute=time.minute // 15 * 15, second=0, microsecond=0)


def save_quarter(folder: Path, readings: list[tuple[datetime, pa.Table]]) -> Path:
    """data/live/readings/2026-12-31/1415+0000.parquet"""
    tables = [
        table.replace_schema_metadata(None).append_column(
            "time", pa.array([time] * len(table), pa.timestamp("s", "UTC"))
        )
        for time, table in readings
    ]
    # Sorted by station, neighbors in the file are nearly equal, so it becomes very small
    table = pa.concat_tables(tables).sort_by([("station_id", "ascending"), ("time", "ascending")])
    path = folder / f"{quarter_of(readings[0][0]):%Y-%m-%d/%H%M%z}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_suffix(".part")
    pq.write_table(table, unfinished, compression="zstd")
    unfinished.replace(path)
    return path


def main() -> None:
    service = Service("recorder")
    consumer = service.consumer()
    consumer.subscribe([READINGS])
    waiting: list[tuple[datetime, pa.Table]] = []
    try:
        for message in service.messages(consumer):
            table, time, _ = unpack(message.value())
            if waiting and quarter_of(time) != quarter_of(waiting[0][0]):
                with WORK.labels(service.name).time():
                    path = save_quarter(service.settings.readings_folder, waiting)
                # The next start begins with this message, the first one that is not in a file
                place = TopicPartition(READINGS, message.partition(), message.offset())
                consumer.commit(offsets=[place], asynchronous=False)
                service.log.info("saved %s with %d readings", path.name, len(waiting))
                waiting = []
            if not waiting or time > waiting[-1][0]:
                waiting.append((time, table))
            service.alive(time, waiting=len(waiting))
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
