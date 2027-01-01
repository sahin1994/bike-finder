"""The last seven days of the live feed, in memory, for the clues.

The feed has a reading every minute, but the models learned from readings 12 minutes apart. So for
every prediction we step back from now: 12 minutes ago, 24 minutes ago, and so on. With all the
one-minute readings, clues such as "bikes that left in the last hour" would count far more riders
than the model has ever seen.
"""

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from bike_finder.clues import add_calendar, find_nearest, make_clues
from bike_finder.config import HISTORY_DAYS, NEW_YORK, STEP

CLOSED = -1
KEEP = timedelta(days=HISTORY_DAYS, hours=3)


def recorded(folder: Path) -> list[tuple[datetime, Path]]:
    """The files of the recorder: when each quarter of an hour began, and where it is."""
    return [
        (datetime.strptime(path.parent.name + path.stem, "%Y-%m-%d%H%M%z"), path)
        for path in sorted(folder.glob("*/*.parquet"))
    ]


class History:
    def __init__(self, stations: pd.DataFrame):
        """stations: one line per station id, with latitude, longitude and capacity."""
        self.times: list[datetime] = []
        self.rows: list[np.ndarray] = []  # for each reading: bikes and docks of every station
        self.set_stations(stations)

    def set_stations(self, stations: pd.DataFrame) -> None:
        """New stations get a place at the end, so old readings still fit."""
        known = getattr(self, "stations", stations.iloc[:0]).index
        order = [*known, *stations.index.difference(known, sort=False)]
        old = getattr(self, "stations", stations.iloc[:0])
        self.stations = pd.concat([stations, old[~old.index.isin(stations.index)]]).loc[order]
        self.nearest = find_nearest(
            self.stations["latitude"].to_numpy(), self.stations["longitude"].to_numpy()
        )

    def add(self, time: datetime, reading: pa.Table) -> bool:
        """Returns False for a reading that is not newer than the last one."""
        if self.times and time <= self.times[-1]:
            return False
        place = self.stations.index.get_indexer(reading["station_id"].to_pylist())
        row = np.full((2, len(self.stations)), CLOSED, dtype="int16")
        known = place >= 0
        row[0, place[known]] = reading["bikes"].to_numpy()[known]
        row[1, place[known]] = reading["docks"].to_numpy()[known]
        self.times.append(time)
        self.rows.append(row)
        while self.times[0] < time - KEEP:
            del self.times[0], self.rows[0]
        return True

    def load(self, folder: Path, now: datetime) -> None:
        """Reads what the recorder saved, so a restart does not forget the last seven days."""
        for started, path in recorded(folder):
            if started > now - KEEP - timedelta(minutes=15):
                table = pq.read_table(path)
                for time in table["time"].unique().sort():
                    rows = table.filter(pa.compute.equal(table["time"], time))
                    self.add(time.as_py(), rows)

    def steps(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Bikes and docks at now, 12 minutes ago, 24 minutes ago ... One line per reading."""
        times = np.array([time.timestamp() for time in self.times]) / 60
        wanted = np.arange(times[-1], times[0] - 0.01, -STEP)[::-1]
        right = np.searchsorted(times, wanted).clip(1, max(len(times) - 1, 1))
        left = right - 1
        right = right.clip(max=len(times) - 1)
        nearer = np.where(wanted - times[left] <= times[right] - wanted, left, right)
        # A hole in the recording stays a hole
        picked = np.unique(nearer[np.abs(times[nearer] - wanted) <= STEP / 2])

        index = pd.DatetimeIndex([self.times[i] for i in picked]).tz_convert(NEW_YORK)
        table = np.full((2, len(picked), len(self.stations)), np.nan, dtype="float32")
        for line, i in enumerate(picked):
            row = self.rows[i]  # may be shorter: made before the newest stations opened
            table[:, line, : row.shape[1]] = np.where(row == CLOSED, np.nan, row)
        columns = self.stations.index
        return tuple(pd.DataFrame(part, index=index, columns=columns) for part in table)

    def clues_now(self) -> pd.DataFrame:
        """The clues of every open station at the newest reading. The index is the station id."""
        bikes, docks = self.steps()
        clues = make_clues(bikes, docks, self.nearest)
        table = pd.DataFrame(
            {name: values[-1] for name, values in clues.items()}, index=self.stations.index
        )
        when = pd.DatetimeIndex([bikes.index[-1]] * len(table))
        add_calendar(table, when, self.stations["capacity"].to_numpy())
        return table[table["now"].notna()]
