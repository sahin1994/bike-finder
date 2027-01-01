"""PyTorch and LightGBM crash together on a Mac, so LightGBM gets its own process here."""

import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from bike_finder.chain import REACH
from bike_finder.chain import chances as plain_chances
from bike_finder.clues import HISTORY_CLUES

torch = pytest.importorskip("torch")
from bike_finder.models.arrivals import ArrivalsModel, Preparer, SpeedNetwork, chances  # noqa: E402
from bike_finder.services.predictor import clue_shift  # noqa: E402


def some_clues(rows=50):
    dice = np.random.default_rng(0)
    names = ["now", "other", "change_12", *HISTORY_CLUES, "capacity", "hour", "weekday"]
    table = pd.DataFrame(dice.uniform(0, 30, (rows, len(names))), columns=names)
    return table.assign(
        now=dice.integers(0, 20, rows),
        other=dice.integers(0, 20, rows),
        hour=dice.uniform(0, 24, rows),
        weekday=dice.integers(0, 7, rows),
    ).astype("float32")


def small_model():
    torch.manual_seed(0)
    prepare = Preparer.learn(some_clues())
    network = SpeedNetwork(3, len(prepare.mean) + 2)
    return ArrivalsModel(network, prepare, ["a", "b", "c"], {"version": "test"})


def test_pytorch_and_the_web_app_use_the_same_math():
    leave, arrive = torch.tensor([[4.0, 0.5], [9.0, 2.0]]), torch.tensor([[1.0, 0.2], [3.0, 14.0]])
    learned = chances(torch.tensor([2, 30]), torch.tensor([20, 35]), leave, arrive).sum(dim=1) / 2
    speeds = np.stack([leave, arrive, np.full((2, 2), 0.5)], axis=2)
    assert plain_chances([2, 30], [20, 35], speeds, 30) == pytest.approx(learned.numpy(), abs=1e-5)
    assert learned.shape == (2, 2 * REACH + 1)


def test_saving_and_loading_changes_nothing(tmp_path):
    model, clues = small_model(), some_clues(4)
    model.save(tmp_path)
    again = ArrivalsModel.load(tmp_path)
    names = ["a", "c", "never seen", "b"]
    assert again.predict(clues, names) == pytest.approx(model.predict(clues, names))


def test_works_without_history_and_for_new_stations():
    model, clues = small_model(), some_clues(4)
    clues[HISTORY_CLUES] = np.nan
    speeds = model.predict(clues, ["new"] * 4)
    assert np.isfinite(speeds).all()
    assert speeds[..., 2].sum(axis=1) == pytest.approx(1, abs=1e-5)


def test_the_network_knows_when_history_is_missing():
    prepare, clues = small_model().prepare, some_clues(2)
    assert prepare(clues)[:, -2:].tolist() == [[0, 0], [0, 0]]
    clues.loc[0, "week_ago"] = np.nan
    assert prepare(clues)[:, -2:].tolist() == [[0, 1], [0, 0]]


def test_a_quiet_night_is_no_alarm_but_a_strange_night_is():
    model, clues = small_model(), some_clues(4000)
    clues["change_12"] = np.where(clues["hour"] < 6, 2, 20) + clues["change_12"] / 100
    model.prepare = Preparer.learn(clues)
    model.about["by_hour"] = model.prepare.by_hour(clues)
    night = clues[clues["hour"].astype(int) == 3]
    assert abs(clue_shift(model, night)["change_12"]) < 0.01
    assert clue_shift(model, night.assign(change_12=20))["change_12"] > 1
    assert "week_ago" not in clue_shift(model, night.assign(week_ago=np.nan))


LIGHTGBM = """
import lightgbm as lgb, numpy as np, pandas as pd, sys, pathlib
from bike_finder.models.boosted import BoostedModel
dice = np.random.default_rng(0)
table = pd.DataFrame({"now": dice.integers(0, 9, 3000), "other": 5, "minutes_ahead": 30.0})
settings = {"objective": "binary", "verbosity": -1}
trees = lgb.train(settings, lgb.Dataset(table, table["now"] == 0), 9)
folder = pathlib.Path(sys.argv[1])
BoostedModel(trees, {"version": "test"}).save(folder)
risk = BoostedModel.load(folder).predict(table[["other", "now"]])  # the order must not matter
assert risk[table["now"] == 0].min() > risk[table["now"] > 0].max()
"""


def test_lightgbm_can_be_saved_and_loaded(tmp_path):
    done = subprocess.run(
        [sys.executable, "-c", LIGHTGBM, str(tmp_path)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
