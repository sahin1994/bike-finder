"""Runs one model on the newest clues.

    python -m bike_finder.services.predictor arrivals   its speeds go to the web app
    python -m bike_finder.services.predictor lightgbm   runs along as a check, nobody sees it

Both save one prediction every 12 minutes, so the checker can see later who was right.

A new version needs no restart: the files change, and the next reading uses them. A version that is
not live yet (see `retraining.py`) runs along here too. Its answers are saved, but never shown.
"""

import argparse
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
from prometheus_client import Gauge

from bike_finder.chain import chance_of
from bike_finder.config import CLUES, HIDDEN, WAITS
from bike_finder.messages import pack, unpack
from bike_finder.retraining import load_model
from bike_finder.services.clue_maker import from_message, is_old
from bike_finder.services.common import WORK, Service, start_from
from bike_finder.store import Store, slot_of

CITY = "city"  # the place in Redis where the web app finds the newest answer
SHIFT = Gauge("bikes_clue_shift", "How far a clue is from what the model learned", ["clue"])
AT_RISK = Gauge("bikes_at_risk", "Stations with a bike now, but a 30% risk to have none", ["model"])


class Place:
    """A folder that holds a model, or nothing. Looks for a newer version at every reading."""

    def __init__(self, name: str, folder: Path):
        self.name, self.about = name, folder / name / "about.json"
        self.model, self._seen = None, None

    def newest(self):
        seen = self.about.stat().st_mtime_ns if self.about.exists() else None
        if seen != self._seen:
            self.model = load_model(self.name, self.about.parent) if seen else None
            self._seen = seen
        return self.model


def risks_of(name: str, answer: np.ndarray, clues: pd.DataFrame) -> dict[int, np.ndarray]:
    """The chance of no bike, for every waiting time we check."""
    if name == "lightgbm":
        return {30: answer}
    bikes = clues["now"].to_numpy("int64")
    room = bikes + clues["other"].to_numpy("int64")
    return {wait: 1 - chance_of("bike", 1, bikes, room, answer, wait) for wait in WAITS}


def save(store: Store, name: str, model, time: datetime, clues: pd.DataFrame, risks: dict) -> None:
    numbers = store.stations()["number"].reindex(clues.index).to_numpy()
    for wait, risk in risks.items():
        store.save_prediction(
            name, model.about["version"], wait, time, numbers, clues["now"].to_numpy(), risk
        )


def run_along(service: Service, store: Store, place: Place, time: datetime, clues) -> None:
    """The hidden version. If it breaks, that is good to know, and the app must not notice."""
    try:
        model = place.newest()
        if model:
            risks = risks_of(place.name, model.predict(clues, clues.index), clues)
            save(store, place.name + HIDDEN, model, time, clues, {30: risks[30]})
    except Exception as problem:
        service.problem("hidden version", problem)


def clue_shift(model, clues: pd.DataFrame) -> dict[str, float]:
    """How far every clue is, on average over the city, from the same hour of the day in training.

    Counted in the usual spreads of that clue. Blank clues and the calendar say nothing, so they
    are left out.
    """
    usual = model.about["by_hour"][int(clues["hour"].iloc[0])]
    today = model.prepare(clues).mean(axis=0)
    return {
        name: float(now - then)
        for name, now, then in zip(model.prepare.columns, today, usual, strict=False)
        if name not in ("hour", "weekday") and clues[name].notna().any()
    }


def for_the_app(clues: pd.DataFrame, speeds: np.ndarray, time: datetime, version: str) -> bytes:
    table = pa.table(
        {
            "station_id": clues.index.tolist(),
            "bikes": clues["now"].to_numpy("int16"),
            "docks": clues["other"].to_numpy("int16"),
            "speeds": speeds.reshape(len(speeds), -1).astype("float32").tolist(),
        }
    )
    return pack(table, time, version=version)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("model", choices=["arrivals", "lightgbm"])
    name = parser.parse_args().model
    service = Service(f"predictor_{name}")
    store = Store(service.settings.database)
    live, hidden = (
        Place(name, folder)
        for folder in (service.settings.models_folder, service.settings.next_folder)
    )
    if live.newest() is None:
        raise SystemExit(f"There is no {name} model yet. Train it with `make train`.")

    consumer = service.consumer()
    start_from(consumer, CLUES)
    version = None
    try:
        for message in service.messages(consumer):
            table, time, _ = unpack(message.value())
            if is_old(time):
                continue
            with WORK.labels(service.name).time():
                model = live.newest()
                if version != model.about["version"]:
                    version = model.about["version"]
                    service.log.info(
                        "using %s, learned to %s", version, model.about["learned_until"]
                    )
                clues = from_message(table)
                answer = model.predict(clues, clues.index)
                risks = risks_of(name, answer, clues)
                if name == "arrivals":
                    service.redis.set(CITY, for_the_app(clues, answer, time, version))
                    SHIFT.clear()
                    for clue, shift in clue_shift(model, clues).items():
                        SHIFT.labels(clue).set(shift)
                if not store.has_prediction(name, slot_of(time)):
                    save(store, name, model, time, clues, risks)
                    run_along(service, store, hidden, time, clues)
            at_risk = int(((risks[30] >= 0.3) & (clues["now"] > 0)).sum())
            AT_RISK.labels(name).set(at_risk)
            service.alive(time, stations=len(clues), at_risk=at_risk, version=version)
    finally:
        consumer.close()
        store.close()


if __name__ == "__main__":
    main()
