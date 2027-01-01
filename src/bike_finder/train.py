"""Trains one of the two models from the clean history.

    uv run python -m bike_finder.train arrivals          compare on October 11 to 31
    uv run python -m bike_finder.train arrivals --final  learn from everything, and save for the app

The live pipeline starts without history: "what usually happens here" is blank in the first days.
So during training we hide those clues in some of the examples, and we test the model both ways.
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from bike_finder.clues import HISTORY_CLUES
from bike_finder.examples import Examples, make_examples
from bike_finder.judge import judge

DATA = Path(__file__).parents[2] / "data"
TUNE_FROM, COMPARE_FROM = "2026-10-04", "2026-10-11"
HIDE_ALL, HIDE_WEEK = 0.15, 0.15  # share of examples without any history, and without last week


def about(name: str, data: Examples, rows: np.ndarray, **more) -> dict:
    time = data.time[rows]
    return {
        "name": name,
        "version": f"{datetime.now(UTC):%Y-%m-%d-%H%M}",
        "learned_from": f"{time.min():%Y-%m-%d}",
        "learned_until": f"{time.max():%Y-%m-%d}",
        "examples": len(rows),
        **more,
    }


def train_arrivals(data: Examples, rows: np.ndarray, rounds: float = 2.5, batch: int = 8192):
    """Shows the network a moment and what happened 1 to 5 readings later, millions of times."""
    import torch

    from bike_finder.chain import REACH
    from bike_finder.models.arrivals import (
        UNKNOWN,
        ArrivalsModel,
        Preparer,
        SpeedNetwork,
        chances,
    )

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    torch.manual_seed(0)
    prepare = Preparer.learn(data.clues.iloc[rows])
    facts = torch.tensor(prepare(data.clues), device=device)
    history = torch.tensor(prepare.history_columns, device=device)
    week = prepare.columns.index("week_ago")
    station = torch.tensor(data.station + 1, device=device)  # 0 is "unknown"
    now = data.clues["now"].to_numpy("int64")
    room = torch.tensor(now + data.clues["other"].to_numpy("int64"), device=device)
    bikes = torch.tensor(now, device=device)

    network = SpeedNetwork(len(data.stations), facts.shape[1]).to(device)
    optimizer = torch.optim.AdamW(network.parameters(), lr=1e-3, weight_decay=1e-3)
    steps = int(rounds * len(rows) / batch)
    schedule = torch.optim.lr_scheduler.OneCycleLR(
        optimizer, max_lr=3e-3, total_steps=steps, pct_start=0.15
    )
    dice = np.random.default_rng(0)
    # Never look past the last moment we may learn from
    last = min(data.reading[rows].max() + 2, len(data.minute) - 1)
    for step in range(1, steps + 1):
        some = dice.choice(rows, batch)
        later = np.minimum(data.reading[some] + dice.integers(1, 6, batch), last)
        minutes = data.minute[later] - data.minute[data.reading[some]]
        change = data.counts[later, data.station[some]] - now[some]
        # Skip closed stations, holes in the archive, and the rare jumps of more than 20 bikes
        usable = (np.abs(change) <= REACH) & (minutes <= 75) & (minutes > 0)
        some, minutes, change = some[usable], minutes[usable], change[usable]

        pick = torch.tensor(some, device=device)
        seen, place = facts[pick].clone(), station[pick].clone()
        hide = torch.rand(len(some), device=device)
        no_day, no_week = hide < HIDE_ALL, hide < HIDE_ALL + HIDE_WEEK
        seen[:, history] = seen[:, history].masked_fill(no_day[:, None], 0)
        seen[:, week] = seen[:, week].masked_fill(no_week, 0)
        seen[:, -2] = seen[:, -2].masked_fill(no_day, 1)
        seen[:, -1] = seen[:, -1].masked_fill(no_week, 1)
        # New stations open all the time, so it must also learn to do without the name
        place = place.masked_fill(torch.rand(len(some), device=device) < 0.03, UNKNOWN)

        network.train()
        leave, arrive, share = network(seen, place)
        part = torch.tensor(minutes / 30, dtype=torch.float32, device=device)[:, None]
        per_scenario = chances(bikes[pick], room[pick], leave * part, arrive * part)
        predicted = (per_scenario * share[..., None]).sum(dim=1)
        happened = torch.tensor(change.astype("int64") + REACH, device=device)
        loss = -torch.log(predicted.gather(1, happened[:, None]) + 1e-6).mean()
        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(network.parameters(), 1.0)
        optimizer.step()
        schedule.step()
        if step % (steps // 5) == 0:
            print(f"step {step:,} of {steps:,}: loss {loss.item():.4f}", flush=True)
    notes = about("arrivals", data, rows, by_hour=prepare.by_hour(data.clues.iloc[rows]))
    return ArrivalsModel(network, prepare, data.stations, notes, device)


def train_lightgbm(data: Examples, rows: np.ndarray, trees: int | None = None):
    """Without a number of trees, the tuning week decides when more trees stop helping."""
    import lightgbm as lgb

    from bike_finder.models.boosted import BoostedModel

    settings = {
        "objective": "binary",
        "learning_rate": 0.05,
        "num_leaves": 127,
        "min_data_in_leaf": 500,
        "feature_fraction": 0.7,
        "bagging_fraction": 0.5,
        "bagging_freq": 1,
        "verbosity": -1,
        "seed": 0,
    }
    table = data.clues.assign(minutes_ahead=data.minutes_ahead).astype("float32")
    hide = np.random.default_rng(0).random(len(table))
    table.loc[hide < HIDE_ALL, HISTORY_CLUES] = np.nan
    table.loc[hide < HIDE_ALL + HIDE_WEEK, "week_ago"] = np.nan
    y = data.empty_later

    if trees is None:
        inside = np.zeros(len(table), bool)
        inside[rows] = True
        learn, tune = inside & data.before(TUNE_FROM), inside & data.since(TUNE_FROM)
        first = lgb.train(
            settings,
            lgb.Dataset(table[learn], y[learn]),
            num_boost_round=1000,
            valid_sets=[lgb.Dataset(table[tune], y[tune])],
            callbacks=[lgb.early_stopping(30, verbose=False)],
        )
        trees = first.best_iteration
    print(trees, "trees", flush=True)
    model = lgb.train(settings, lgb.Dataset(table.iloc[rows], y[rows]), trees)
    return BoostedModel(model, about("lightgbm", data, rows, trees=trees))


def empty_risk(model, clues: pd.DataFrame, station_ids, minutes: np.ndarray) -> np.ndarray:
    """The chance of no bike, `minutes` later, from either model."""
    if model.name == "lightgbm":
        table = clues.assign(minutes_ahead=minutes.astype("float32"))
        return model.trees.predict(table[model.trees.feature_name()])
    from bike_finder.chain import chance_of

    bikes = clues["now"].to_numpy("int64")
    room = bikes + clues["other"].to_numpy("int64")
    parts = [slice(first, first + 50_000) for first in range(0, len(clues), 50_000)]
    return np.concatenate(
        [
            1
            - chance_of(
                "bike",
                1,
                bikes[part],
                room[part],
                model.predict(clues.iloc[part], station_ids[part]),
                minutes[part],
            )
            for part in parts
        ]
    )


def compare(model, data: Examples, sample: int = 1_500_000) -> dict:
    """Scores the model on days it never saw: with all clues, and like on its first live day."""
    rows = np.nonzero(data.since(COMPARE_FROM))[0]
    rows = np.sort(np.random.default_rng(1).choice(rows, min(sample, len(rows)), replace=False))
    names = np.asarray(data.stations)[data.station[rows]]
    clues, truth = data.clues.iloc[rows], data.empty_later[rows]
    had_bike = (clues["now"] > 0).to_numpy()
    blank = clues.copy()
    blank[HISTORY_CLUES] = np.nan
    situations = {
        "all clues": (clues, names),
        "last week missing": (clues.assign(week_ago=np.nan), names),
        "no history (first day)": (blank, names),
        "unknown stations": (clues, np.full(len(names), "new")),
    }
    result = {}
    for label, (table, who) in situations.items():
        if label.startswith("unknown") and model.name == "lightgbm":
            continue
        risk = empty_risk(model, table, who, data.minutes_ahead[rows])
        result[label] = judge(risk, truth, had_bike)
        print(label, {k: round(v, 2) for k, v in result[label].items()}, flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("model", choices=["arrivals", "lightgbm"])
    parser.add_argument("--final", action="store_true", help="learn from all days and save it")
    choice = parser.parse_args()
    data = make_examples(DATA / "clean")
    print(f"{len(data.clues):,} examples", flush=True)
    scores = DATA / "models" / f"{choice.model}-comparison.json"

    if not choice.final:
        rows = np.nonzero(data.before(COMPARE_FROM))[0]
        train = train_arrivals if choice.model == "arrivals" else train_lightgbm
        model = train(data, rows)
        scores.parent.mkdir(parents=True, exist_ok=True)
        scores.write_text(json.dumps({"about": model.about, "scores": compare(model, data)}))
        return

    # The comparison decided the recipe. Now the same recipe on every day we have.
    earlier = json.loads(scores.read_text())
    rows = np.arange(len(data.clues))
    if choice.model == "arrivals":
        model = train_arrivals(data, rows)
    else:
        model = train_lightgbm(data, rows, trees=earlier["about"]["trees"])
    model.about["scores"] = earlier["scores"]
    folder = DATA / "models" / "live" / choice.model
    model.save(folder)
    print("saved", folder)


if __name__ == "__main__":
    main()
