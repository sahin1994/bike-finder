"""PostgreSQL: the stations, every prediction we want to check, and the scores."""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from bike_finder.config import HIDDEN, NEW_YORK, STEP

SCHEMA = Path(__file__).with_name("schema.sql").read_text()


def slot_of(time: datetime) -> datetime:
    """The 12-minute slot a moment belongs to. Both models store one prediction per slot."""
    seconds = STEP * 60
    return datetime.fromtimestamp(time.timestamp() // seconds * seconds, tz=time.tzinfo)


class Store:
    def __init__(self, url: str):
        self.pool = ConnectionPool(url, min_size=1, max_size=4, open=True)
        with self.pool.connection() as db:
            # Services start together. The lock makes them create the tables one after another.
            db.execute("select pg_advisory_xact_lock(1)")
            db.execute(SCHEMA)

    def close(self) -> None:
        self.pool.close()

    # ---------- Stations ----------

    def save_stations(self, stations: list[tuple]) -> None:
        with self.pool.connection() as db, db.cursor() as cursor:
            cursor.executemany(
                """
                insert into stations (station_id, name, latitude, longitude, capacity)
                values (%s, %s, %s, %s, %s)
                on conflict (station_id) do update set
                    name = excluded.name, latitude = excluded.latitude,
                    longitude = excluded.longitude, capacity = excluded.capacity,
                    updated_at = now()
                """,
                stations,
            )

    def stations(self) -> pd.DataFrame:
        with self.pool.connection() as db:
            rows = db.execute(
                """
                select station_id, number, name, latitude, longitude, capacity
                from stations order by number
                """
            ).fetchall()
        columns = ["station_id", "number", "name", "latitude", "longitude", "capacity"]
        return pd.DataFrame(rows, columns=columns).set_index("station_id")

    # ---------- Predictions ----------

    def has_prediction(self, model: str, slot: datetime) -> bool:
        with self.pool.connection() as db:
            found = db.execute(
                "select 1 from predictions where slot = %s and model = %s limit 1", (slot, model)
            )
            return found.fetchone() is not None

    def save_prediction(self, model, version, wait, made_at, stations, bikes, risk) -> None:
        with self.pool.connection() as db:
            db.execute(
                """
                insert into predictions
                    (slot, model, wait, made_at, version, stations, bikes, risk)
                values (%s, %s, %s, %s, %s, %s, %s::smallint[], %s::real[])
                on conflict do nothing
                """,
                (
                    slot_of(made_at),
                    model,
                    wait,
                    made_at,
                    version,
                    [int(v) for v in stations],
                    [int(v) for v in bikes],
                    [float(v) for v in risk],
                ),
            )

    def due(self, now: datetime) -> list[dict]:
        """Predictions whose waiting time is over, and that nobody has checked yet."""
        with self.pool.connection() as db, db.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                select slot, model, wait, made_at, stations from predictions
                where checked_at is null and made_at + wait * interval '1 minute' <= %s
                order by made_at
                """,
                (now,),
            ).fetchall()

    def save_outcome(self, slot, model, wait, later: list[int | None] | None) -> None:
        with self.pool.connection() as db:
            db.execute(
                """
                update predictions set later = %s::smallint[], checked_at = now()
                where slot = %s and model = %s and wait = %s
                """,
                (later, slot, model, wait),
            )

    def checked_on(self, day: date, model: str, wait: int) -> tuple[np.ndarray, ...]:
        """(risk, bikes then, bikes later) of all checked predictions made on this day."""
        with self.pool.connection() as db:
            rows = db.execute(
                """
                select risk, bikes, later from predictions
                where (made_at at time zone %s)::date = %s and model = %s and wait = %s
                  and made_at > %s::date - interval '1 day'
                  and made_at < %s::date + interval '2 days'
                  and later is not null
                order by slot
                """,
                (NEW_YORK, day, model, wait, day, day),
            ).fetchall()
        if not rows:
            return tuple(np.empty(0) for _ in range(3))
        risk, bikes, later = (np.concatenate([row[i] for row in rows]) for i in range(3))
        later = np.array([np.nan if v is None else v for v in later], dtype="float32")
        known = ~np.isnan(later)
        return risk[known].astype(float), bikes[known].astype(int), later[known].astype(int)

    def moment(self, model: str, wait: int, before: datetime) -> dict | None:
        """The newest checked prediction made before this time."""
        with self.pool.connection() as db, db.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                select made_at, stations, bikes, risk, later from predictions
                where model = %s and wait = %s and later is not null and made_at < %s
                order by slot desc limit 1
                """,
                (model, wait, before),
            ).fetchone()

    def side_by_side(self, model: str, version: str, days: int = 7) -> dict | None:
        """What the live and a hidden version said about the same moments, and what happened."""
        with self.pool.connection() as db:
            rows = db.execute(
                """
                select hidden.risk, live.risk, live.bikes, live.later, live.slot
                from predictions hidden join predictions live using (slot, wait)
                where hidden.model = %s and hidden.version = %s and live.model = %s and wait = 30
                  and hidden.stations = live.stations
                  and hidden.later is not null and live.later is not null
                  and slot > now() - %s * interval '1 day'
                order by slot
                """,
                (model + HIDDEN, version, model, days),
            ).fetchall()
        if not rows:
            return None
        hidden, live, bikes, later = (np.concatenate([row[i] for row in rows]) for i in range(4))
        known = np.array([v is not None for v in later])
        return {
            "hidden": hidden[known].astype(float),
            "live": live[known].astype(float),
            "bikes": bikes[known].astype(int),
            "later": later[known].astype(int),
            "hours": len(rows) * STEP / 60,
        }

    def newest_check(self, model: str) -> datetime | None:
        """The newest moment of this model whose answer is known."""
        with self.pool.connection() as db:
            query = "select max(slot) from predictions where model = %s and later is not null"
            return db.execute(query, (model,)).fetchone()[0]

    def forget_before(self, limit: datetime) -> None:
        with self.pool.connection() as db:
            db.execute("delete from predictions where slot < %s", (limit,))

    # ---------- Scores ----------

    def save_score(self, day: date, model: str, wait: int, score: dict) -> None:
        with self.pool.connection() as db:
            db.execute(
                """
                insert into daily_scores values
                    (%(day)s, %(model)s, %(wait)s, %(moments)s, %(warnings)s, %(came_true)s,
                     %(ran_out)s, %(squared_error)s, %(buckets)s)
                on conflict (day, model, wait) do update set
                    moments = excluded.moments, warnings = excluded.warnings,
                    came_true = excluded.came_true, ran_out = excluded.ran_out,
                    squared_error = excluded.squared_error, buckets = excluded.buckets
                """,
                {
                    **score,
                    "day": day,
                    "model": model,
                    "wait": wait,
                    "buckets": json.dumps(score["buckets"]),
                },
            )

    def scores(self, days: int = 30) -> list[dict]:
        with self.pool.connection() as db, db.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "select * from daily_scores where day > current_date - %s::int order by day",
                (days,),
            ).fetchall()


OLD = timedelta(days=30)  # the predictions themselves are kept this long
