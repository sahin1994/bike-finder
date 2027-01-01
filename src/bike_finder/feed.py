"""Reads the operator's public live feed (GBFS) and refuses readings that cannot be right."""

import gzip
import json
from datetime import UTC, datetime, timedelta
from urllib.request import Request, urlopen

import pyarrow as pa


class BadReading(Exception):
    """The feed answered, but the numbers cannot be right."""


def fetch(url: str) -> dict:
    # A general name: we never send who runs this
    request = Request(url, headers={"Accept-Encoding": "gzip", "User-Agent": "bike-finder"})
    with urlopen(request, timeout=20) as answer:
        body = answer.read()
        if answer.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return json.loads(body)


def read_status(answer: dict, now: datetime) -> tuple[datetime, pa.Table]:
    """The bikes and free docks at every open station, and when they were counted."""
    time = datetime.fromtimestamp(answer["last_updated"], UTC)
    if not now - timedelta(minutes=30) < time < now + timedelta(minutes=2):
        raise BadReading(f"the reading is from {time:%Y-%m-%d %H:%M}, and it is {now:%H:%M}")

    stations = answer["data"]["stations"]
    # Closed stations say 0 bikes, which would look like "just ran out"
    is_open = [s for s in stations if s["is_installed"] and s["is_renting"] and s["is_returning"]]
    if len(is_open) < 1000 or len(is_open) < 0.5 * len(stations):
        raise BadReading(f"only {len(is_open)} of {len(stations)} stations are open")
    bikes = [s["num_bikes_available"] for s in is_open]
    docks = [s["num_docks_available"] for s in is_open]
    if min(bikes) < 0 or min(docks) < 0 or max(bikes) > 500 or max(docks) > 500:
        raise BadReading("a station has fewer than 0 or more than 500 bikes or docks")
    if len({s["station_id"] for s in is_open}) < len(is_open):
        raise BadReading("a station is in the list twice")
    return time, pa.table(
        {
            "station_id": [s["station_id"] for s in is_open],
            "bikes": pa.array(bikes, pa.int16()),
            "docks": pa.array(docks, pa.int16()),
        }
    )


def read_stations(answer: dict) -> list[tuple]:
    """(id, name, latitude, longitude, capacity) of every station that has docks."""
    return [
        (s["station_id"], s["name"], s["lat"], s["lon"], s["capacity"])
        for s in answer["data"]["stations"]
        if s.get("capacity", 0) > 0 and s["lat"] and s["lon"]
    ]
