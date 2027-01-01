"""Retraining, step by step. Every step is a plain function; `pipeline.py` puts them in Dagster.

1. gather    joins the archive and our own live readings, and checks them
2. train     teaches a new model everything except the newest days
3. compare   lets the new and the live model predict those newest days, which neither has seen
4. keep      saves the new version in MLflow. If it passed, it runs along with the live one, hidden

Nothing goes live by itself. Somebody has to press the button, and that runs `go_live`.
"""

import json
import shutil
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from bike_finder.config import NEW_YORK, Settings
from bike_finder.files import place
from bike_finder.history import recorded
from bike_finder.store import slot_of

TEST_SHARE = 0.3  # the newest part of the new readings is kept for the comparison
LUCK = {"honesty_error": 0.1, "right": 1.0}  # smaller differences than these mean nothing
QUARTER = 0.25  # hours in one file of the recorder


class NotReady(Exception):
    """The readings cannot be used for a training. The message says why, for people."""


def new_hours(folder: Path, since: datetime) -> float:
    """How many hours the recorder saved after this moment."""
    return QUARTER * sum(started >= since for started, _ in recorded(folder))


# ---------- 1. Gather ----------


def thin(files: list[Path]) -> pd.DataFrame:
    """One reading per 12 minutes, like in the archive, although we record one every minute."""
    parts, seen = [], set()
    for path in files:
        table = pq.read_table(path).to_pandas()
        for time, reading in table.groupby("time"):
            if slot_of(time) not in seen:
                seen.add(slot_of(time))
                parts.append(reading)
    live = pd.concat(parts, ignore_index=True)
    live["time"] = live["time"].dt.tz_convert(NEW_YORK).astype(f"datetime64[us, {NEW_YORK}]")
    return live.astype({"bikes": "int64", "docks": "int64"})


def gather(settings: Settings, stations: pd.DataFrame, since: datetime) -> dict:
    """Writes the training table. `since`: up to here, earlier versions have seen the readings."""
    files = recorded(settings.readings_folder)
    new = [started for started, _ in files if started >= since]
    hours, enough = QUARTER * len(new), settings.enough_hours
    if hours < enough:
        raise NotReady(f"There are {hours:.0f} hours of new readings. It takes {enough:.0f}.")

    live = thin([path for _, path in files])
    archive = pd.read_parquet(settings.data / "clean" / "readings.parquet")
    archive = archive[archive["time"] < live["time"].min()]
    known = pd.read_parquet(settings.data / "clean" / "stations.parquet")
    check(live, archive)

    # The live list knows the newest names. The archive adds stations that have closed since.
    columns = ["name", "latitude", "longitude", "capacity"]
    everyone = pd.concat([stations[columns], known.loc[~known.index.isin(stations.index), columns]])
    everyone.index.name = "station_id"
    readings = pd.concat([archive, live[archive.columns]], ignore_index=True)
    readings = readings[readings["station_id"].isin(everyone.index)]

    folder = settings.workshop
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    readings.to_parquet(folder / "readings.parquet")
    everyone.to_parquet(folder / "stations.parquet")
    return {
        "test_from": new[int(len(new) * (1 - TEST_SHARE))].isoformat(),
        "data_until": live["time"].max().isoformat(),
        "new_hours": hours,
        "readings": int(readings["time"].nunique()),
        "stations": int(readings["station_id"].nunique()),
    }


def check(live: pd.DataFrame, archive: pd.DataFrame) -> None:
    """Stops a training on broken readings. A bad model would only show up days later."""
    if live[["bikes", "docks"]].min().min() < 0:
        raise NotReady("Some stations have fewer than 0 bikes or docks.")
    usual = archive.groupby("time")["station_id"].size().median()
    now = live.groupby("time")["station_id"].size().median()
    if now < 0.8 * usual:
        raise NotReady(f"A reading has {now:.0f} stations. In the archive it had {usual:.0f}.")
    frozen = live.groupby("station_id")["bikes"].nunique().eq(1).mean()
    if frozen > 0.5:
        raise NotReady(f"At {frozen:.0%} of the stations the number of bikes never changes.")


# ---------- 2. Train ----------


def load_model(name: str, folder: Path):
    """PyTorch and LightGBM must never be loaded in the same process: together they crash."""
    if name.startswith("arrivals"):
        from bike_finder.models.arrivals import ArrivalsModel as Model
    else:
        from bike_finder.models.boosted import BoostedModel as Model
    return Model.load(folder)


def train(name: str, settings: Settings, plan: dict) -> dict:
    """The same recipe as for the first version, on more days."""
    from bike_finder import train as recipes
    from bike_finder.examples import make_examples

    data = make_examples(settings.workshop)
    rows = np.nonzero(data.before(plan["test_from"]))[0]
    if name == "arrivals":
        model = recipes.train_arrivals(data, rows)
    else:
        live = json.loads((settings.models_folder / name / "about.json").read_text())
        model = recipes.train_lightgbm(data, rows, trees=live["trees"])
    model.about |= {"data_until": plan["data_until"], "new_hours": plan["new_hours"]}
    model.save(settings.workshop / name)
    return model.about


# ---------- 3. Compare ----------


def verdict(new: dict, live: dict) -> tuple[bool, str]:
    """The rule that decides whether a new version may run along."""
    error = new["honesty_error"] - live["honesty_error"]
    right = new["right"] - live["right"]
    if error > LUCK["honesty_error"]:
        return False, "Its percentages are less honest than those of the live version."
    if right < -LUCK["right"]:
        return False, "Fewer of its warnings came true than those of the live version."
    if error < -LUCK["honesty_error"] or right > LUCK["right"]:
        return True, "It did better than the live version."
    return True, "It did about as well as the live version."


def compare(name: str, settings: Settings, plan: dict, sample: int = 1_500_000) -> dict:
    """Both versions answer the same questions, about days that neither of them learned from."""
    from bike_finder.examples import make_examples
    from bike_finder.judge import judge
    from bike_finder.train import empty_risk

    data = make_examples(settings.workshop)
    rows = np.nonzero(data.since(plan["test_from"]))[0]
    rows = np.sort(np.random.default_rng(1).choice(rows, min(sample, len(rows)), replace=False))
    clues, truth = data.clues.iloc[rows], data.empty_later[rows]
    who, minutes = np.asarray(data.stations)[data.station[rows]], data.minutes_ahead[rows]
    scores = {}
    # Loading the new version from its files also proves that the files are complete
    for label, folder in {"new": settings.workshop, "live": settings.models_folder}.items():
        risk = empty_risk(load_model(name, folder / name), clues, who, minutes)
        scores[label] = judge(risk, truth, (clues["now"] > 0).to_numpy())
    passed, why = verdict(scores["new"], scores["live"])
    return {
        **scores,
        "passed": passed,
        "why": why,
        "moments": len(rows),
        "from": f"{data.time[rows].min():%Y-%m-%d}",
        "until": f"{data.time[rows].max():%Y-%m-%d}",
    }


# ---------- 4. Keep, and later: go live ----------


def keep(name: str, settings: Settings, registry, result: dict) -> int:
    """Every version is kept, also the ones that did not pass. Returns its number."""
    folder = settings.workshop / name
    number = registry.save(name, folder, result)
    if result["passed"]:
        place(folder, settings.next_folder / name)
        registry.point(name, "next", number)
    return number


def go_live(name: str, version: int, settings: Settings, registry) -> None:
    """Also the way back: an older version goes live in the same way."""
    folder = registry.fetch(name, version, settings.workshop.parent / "fetched")
    load_model(name, folder)  # better to fail here than in the predictor
    place(folder, settings.models_folder / name)
    registry.point(name, "live", version)
    if registry.pointer(name, "next") == version:
        stop_running_along(name, settings, registry)


def stop_running_along(name: str, settings: Settings, registry) -> None:
    shutil.rmtree(settings.next_folder / name, ignore_errors=True)
    registry.unpoint(name, "next")
