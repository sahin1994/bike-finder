"""A tiny made-up city, so no test needs the real bike data."""

import os
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import psycopg
import pyarrow as pa
import pytest

from bike_finder.store import Store

# Yesterday at noon, because old scores disappear after 30 days
YESTERDAY = datetime.now(UTC) - timedelta(days=1)
START = YESTERDAY.replace(hour=12, minute=0, second=12, microsecond=0)
SERVER = os.environ.get("BF_TEST_SERVER", "postgresql://postgres:local-only@127.0.0.1:5435")


@pytest.fixture
def stations() -> pd.DataFrame:
    """Twelve stations in a row, about 100 meters apart."""
    ids = [f"s{i}" for i in range(12)]
    return pd.DataFrame(
        {
            "name": [f"Street {i}" for i in range(12)],
            "latitude": 40.75 + 0.001 * np.arange(12),
            "longitude": -73.99,
            "capacity": 20,
        },
        index=pd.Index(ids, name="station_id"),
    )


def reading(bikes: dict[str, int], room: int = 20) -> pa.Table:
    counts = list(bikes.values())
    return pa.table(
        {
            "station_id": list(bikes),
            "bikes": pa.array(counts, pa.int16()),
            "docks": pa.array([room - count for count in counts], pa.int16()),
        }
    )


def one_minute_readings(stations, minutes: int, seed: int = 0):
    """A random walk for every station, one reading a minute."""
    dice = np.random.default_rng(seed)
    bikes = np.full(len(stations), 8)
    for minute in range(minutes):
        bikes = np.clip(bikes + dice.integers(-1, 2, len(stations)), 0, 20)
        counts = dict(zip(stations.index, bikes.tolist(), strict=True))
        yield START + timedelta(minutes=minute), reading(counts)


@pytest.fixture
def store():
    """An empty database next to the real one. Skipped when no server is running (`make up`)."""
    try:
        with psycopg.connect(f"{SERVER}/postgres", autocommit=True, connect_timeout=2) as db:
            db.execute("drop database if exists bikes_test with (force)")
            db.execute("create database bikes_test")
    except psycopg.OperationalError:
        if os.environ.get("CI"):
            raise
        pytest.skip("PostgreSQL is not running")
    store = Store(f"{SERVER}/bikes_test")
    yield store
    store.close()
