from datetime import timedelta

import numpy as np
import pytest
from conftest import START, reading

from bike_finder.judge import judge
from bike_finder.services.checker import check, score
from bike_finder.store import slot_of


def test_score_counts_what_happened():
    risk = np.linspace(0, 0.99, 100)
    bikes = np.ones(100, int)
    later = np.where(risk > 0.5, 0, 3)
    result = score(risk, bikes, later)
    assert (result["moments"], result["warnings"], result["came_true"]) == (100, 1, 1)
    assert result["ran_out"] == 49
    assert sum(count for count, _, _ in result["buckets"]) == 100


def test_only_stations_with_a_bike_get_a_warning():
    risk = np.array([1.0] * 50 + [0.2] * 100)
    bikes = np.array([0] * 50 + [1] * 100)
    later = np.array([0] * 50 + [2] * 100)
    assert score(risk, bikes, later)["came_true"] == 0


def test_live_and_training_use_the_same_score():
    dice = np.random.default_rng(0)
    risk, bikes = dice.random(5000), dice.integers(0, 5, 5000)
    later = np.where(dice.random(5000) < risk, 0, 2)
    live, training = score(risk, bikes, later), judge(risk, later == 0, bikes > 0)
    assert 100 * live["came_true"] / live["warnings"] == pytest.approx(training["right"])
    assert 1000 * live["squared_error"] / 5000 == pytest.approx(training["honesty_error"])


def prepare(store, count=3):
    store.save_stations([(f"s{i}", f"Street {i}", 40.7, -74.0, 20) for i in range(count)])
    numbers = store.stations()["number"].tolist()
    store.save_prediction("arrivals", "v1", 30, START, numbers, [1, 2, 3], [0.9, 0.1, 0.2])
    return numbers


def test_waits_until_the_time_has_passed(store):
    prepare(store)
    city = reading({"s0": 0, "s1": 2})  # s2 is closed
    assert check(store, START + timedelta(minutes=29), city) == 0
    assert check(store, START + timedelta(minutes=30), city) == 1
    assert check(store, START + timedelta(minutes=31), city) == 0  # only once

    [day] = store.scores()
    assert (day["moments"], day["ran_out"]) == (2, 1)  # the closed station does not count
    moment = store.moment("arrivals", 30, START + timedelta(hours=1))
    assert moment["later"] == [0, 2, None]


def test_a_late_reading_answers_nothing(store):
    """After a pause of hours, "30 minutes later" was never seen. That is not a zero."""
    prepare(store)
    assert check(store, START + timedelta(hours=3), reading({"s0": 0})) == 0
    assert store.scores() == []
    assert store.due(START + timedelta(hours=4)) == []


def test_one_prediction_per_slot(store):
    numbers = prepare(store)
    store.save_prediction(
        "arrivals", "v2", 30, START + timedelta(minutes=1), numbers, [9] * 3, [0] * 3
    )
    assert store.has_prediction("arrivals", slot_of(START))
    assert [row["made_at"] for row in store.due(START + timedelta(hours=1))] == [START]
