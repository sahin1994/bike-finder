"""The clues a model gets for every station: the same code for training and for live predictions.

Works on wide tables: one line per reading, one column per station. The archive has a reading
about every 12 minutes, so the models learned from 12-minute steps. The live feed is faster. It must
be cut into the same steps first (see `history.py`), or the clues would mean something else.
"""

import warnings

import numpy as np
import pandas as pd

# What usually happens here. These are missing in the first days after a fresh start.
HISTORY_CLUES = [
    "none_24h",
    "yesterday",
    "week_ago",
    "usual_count",
    "usually_none",
    "usually_leave",
    "usually_arrive",
]


def find_nearest(latitude: np.ndarray, longitude: np.ndarray, count: int = 10) -> np.ndarray:
    """For every station, the other stations from near to far."""
    north = 111.2 * latitude
    east = 111.2 * longitude * np.cos(np.radians(40.75))
    distance = np.hypot(north[:, None] - north, east[:, None] - east)
    np.fill_diagonal(distance, np.inf)
    return np.argsort(distance, axis=1)[:, :count]


def shifted(table: pd.DataFrame, minutes: float, tolerance: float = 10) -> pd.DataFrame:
    """What each station had this many minutes later (or, with a minus, earlier)."""
    moved = table.reindex(
        table.index + pd.Timedelta(minutes=minutes),
        method="nearest",
        tolerance=pd.Timedelta(minutes=tolerance),
    )
    moved.index = table.index
    return moved


def make_clues(
    wanted: pd.DataFrame, other: pd.DataFrame, nearest: np.ndarray
) -> dict[str, np.ndarray]:
    """All clues for all stations and readings.

    For bikes: wanted=bikes, other=docks. For docks: swapped. Every clue uses only what was known at
    that moment. "Yesterday" means yesterday at the time you would arrive, which is in the past.
    """

    def nearby(table, count):
        """The average over the nearest stations. Closed stations are skipped."""
        return np.nanmean(table.to_numpy()[:, nearest[:, :count]], axis=2)

    def past_week(table, minutes):
        """The average over the last 7 days at this time of day, plus some minutes."""
        days = [shifted(table, minutes - day * 24 * 60).to_numpy() for day in range(1, 8)]
        return np.nanmean(days, axis=0)

    none_left = (wanted == 0).astype("float32").where(wanted.notna())
    step = wanted.diff()  # change since the reading before
    left, arrived = (-step).clip(lower=0), step.clip(lower=0)
    left_60, arrived_60 = left.rolling("60min").sum(), arrived.rolling("60min").sum()
    change_30 = wanted - shifted(wanted, -30)

    with warnings.catch_warnings():
        # A station whose neighbors are all closed has no average. The clue stays blank.
        warnings.filterwarnings("ignore", message="Mean of empty slice")
        clues = {
            # The station right now, and in the last hours
            "now": wanted,
            "other": other,
            "change_12": wanted - shifted(wanted, -12, tolerance=5),
            "change_30": change_30,
            "change_60": wanted - shifted(wanted, -60),
            "left_30": left.rolling("30min").sum(),
            "arrived_30": arrived.rolling("30min").sum(),
            "left_60": left_60,
            "arrived_60": arrived_60,
            "moves_3h": step.abs().rolling("180min").sum(),
            "lowest_60": wanted.rolling("60min").min(),
            "none_24h": none_left.rolling("24h").mean(),
            # The stations nearby
            "near3": nearby(wanted, 3),
            "near10": nearby(wanted, 10),
            "near3_none": nearby(none_left, 3),
            "near10_change": nearby(change_30, 10),
            "near10_left": nearby(left_60, 10),
            "near10_arrived": nearby(arrived_60, 10),
            # What usually happens here at this time of day
            "yesterday": shifted(wanted, 30 - 24 * 60),
            "week_ago": shifted(wanted, 30 - 7 * 24 * 60),
            "usual_count": past_week(wanted, 30),
            "usually_none": past_week(none_left, 30),
            "usually_leave": past_week(left_60, 60),
            "usually_arrive": past_week(arrived_60, 60),
        }
    return {name: np.asarray(table, dtype="float32") for name, table in clues.items()}


def add_calendar(table: pd.DataFrame, when: pd.DatetimeIndex, capacity: np.ndarray) -> pd.DataFrame:
    """Adds the size of the station and the New York time. Changes the table and returns it."""
    table["capacity"] = np.asarray(capacity, dtype="float32")
    table["hour"] = (when.hour + when.minute / 60).to_numpy("float32")
    table["weekday"] = when.day_of_week.to_numpy("float32")
    return table
