"""Waits until a prediction's time has passed, looks at what happened, and keeps the score."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow as pa
from prometheus_client import Gauge

from bike_finder.config import HIDDEN, NEW_YORK, READINGS
from bike_finder.judge import riskiest
from bike_finder.messages import unpack
from bike_finder.services.common import WORK, Service
from bike_finder.store import OLD, Store

TOO_LATE = timedelta(minutes=5)  # a reading later than this does not answer the question
RIGHT = Gauge(
    "bikes_warnings_right", "Share of today's strongest warnings that came true", ["model"]
)
GAP = Gauge("bikes_promise_gap", "What it says minus what happens, in points", ["model", "wait"])


def outcome(reading: pa.Table, numbers: pd.Series, stations: list[int]) -> list[int | None]:
    """Bikes at these stations in this reading. A closed station gives None."""
    places = numbers.reindex(reading["station_id"].to_pylist()).to_numpy()
    bikes = dict(zip(places, reading["bikes"].to_pylist(), strict=True))
    return [bikes.get(number) for number in stations]


def score(risk: np.ndarray, bikes: np.ndarray, later: np.ndarray) -> dict:
    """The score of one day, in numbers that can be added up over days."""
    empty, had_bike = later == 0, bikes > 0
    warned = riskiest(risk, had_bike)
    bucket = np.minimum((risk * 10).astype(int), 9)
    return {
        "moments": len(risk),
        "warnings": int(warned.sum()),
        "came_true": int((warned & empty).sum()),
        "ran_out": int((had_bike & empty).sum()),
        "squared_error": float(((risk - empty) ** 2).sum()),
        "buckets": [
            [
                int((bucket == b).sum()),
                float(risk[bucket == b].sum()),
                int(empty[bucket == b].sum()),
            ]
            for b in range(10)
        ],
    }


def check(store: Store, time: datetime, reading: pa.Table) -> int:
    """Checks every prediction whose time has come. Returns how many it could check."""
    due = store.due(time)
    if not due:
        return 0
    numbers = store.stations()["number"]
    days, checked = set(), 0
    for row in due:
        arrival = row["made_at"] + timedelta(minutes=row["wait"])
        in_time = time - arrival <= TOO_LATE
        later = outcome(reading, numbers, row["stations"]) if in_time else None
        store.save_outcome(row["slot"], row["model"], row["wait"], later)
        if in_time and not row["model"].endswith(HIDDEN):  # those get their own comparison
            checked += 1
            day = row["made_at"].astimezone(ZoneInfo(NEW_YORK)).date()
            days.add((day, row["model"], row["wait"]))
    for day, model, wait in days:
        result = score(*store.checked_on(day, model, wait))
        store.save_score(day, model, wait, result)
        said = sum(b[1] for b in result["buckets"])
        happened = sum(b[2] for b in result["buckets"])
        GAP.labels(model, str(wait)).set(100 * (said - happened) / max(result["moments"], 1))
        if wait == 30 and result["warnings"]:
            RIGHT.labels(model).set(result["came_true"] / result["warnings"])
    return checked


def main() -> None:
    service = Service("checker")
    store = Store(service.settings.database)
    consumer = service.consumer()
    consumer.subscribe([READINGS])
    try:
        for message in service.messages(consumer):
            table, time, _ = unpack(message.value())
            with WORK.labels(service.name).time():
                checked = check(store, time, table)
                store.forget_before(time - OLD)
            consumer.commit(message, asynchronous=False)
            service.alive(time, checked=checked)
    finally:
        consumer.close()
        store.close()


if __name__ == "__main__":
    main()
