"""Training examples: the clues at one moment, and what happened after it."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from bike_finder.clues import add_calendar, find_nearest, make_clues, shifted

FIRST_DAY = "2026-09-18"  # the week before it only supplies history ("same time last week")


@dataclass
class Examples:
    clues: pd.DataFrame  # one row per station and reading
    empty_later: np.ndarray  # no bike at the reading closest to 30 minutes later
    minutes_ahead: np.ndarray  # how many minutes later that reading was
    time: pd.DatetimeIndex
    reading: np.ndarray  # line in `counts`
    station: np.ndarray  # column in `counts`
    stations: list[str]
    counts: np.ndarray  # reading x station: bikes, blank when closed
    minute: np.ndarray  # when each reading was made, in minutes since the first one

    def before(self, when: str) -> np.ndarray:
        """Leaves a one-hour hole, so that no answer reaches past this moment."""
        limit = pd.Timestamp(when, tz=self.time.tz) - pd.Timedelta(hours=1)
        return np.asarray(self.time < limit)

    def since(self, when: str) -> np.ndarray:
        return np.asarray(self.time >= pd.Timestamp(when, tz=self.time.tz))


def make_examples(folder: Path, first_day: str = FIRST_DAY) -> Examples:
    """Reads the clean tables that notebook 1 saved."""
    readings = pd.read_parquet(folder / "readings.parquet")
    stations = pd.read_parquet(folder / "stations.parquet")
    bikes = readings.pivot(index="time", columns="station_id", values="bikes").astype("float32")
    docks = readings.pivot(index="time", columns="station_id", values="docks").astype("float32")
    stations = stations.loc[bikes.columns]
    nearest = find_nearest(stations["latitude"].to_numpy(), stations["longitude"].to_numpy())

    clues = make_clues(bikes, docks, nearest)
    later = shifted(bikes, 30)
    usable = (bikes.notna() & later.notna()).to_numpy(copy=True)
    usable[bikes.index < first_day] = False
    line, column = np.nonzero(usable)

    table = pd.DataFrame({name: values[line, column] for name, values in clues.items()})
    when = bikes.index[line]
    add_calendar(table, when, stations["capacity"].to_numpy()[column])
    minute = ((bikes.index - bikes.index[0]).total_seconds() / 60).to_numpy()
    arrival = bikes.index + pd.Timedelta(minutes=30)
    closest = bikes.index.get_indexer(arrival, method="nearest")
    return Examples(
        clues=table,
        empty_later=(later.to_numpy() == 0)[line, column],
        minutes_ahead=(minute[closest] - minute)[line].astype("float32"),
        time=when,
        reading=line,
        station=column,
        stations=list(bikes.columns),
        counts=bikes.to_numpy(),
        minute=minute,
    )
