import json
from pathlib import Path

import numpy as np
import pytest

from bike_finder.chain import REACH, chance_of, chances

SHARED = Path(__file__).parents[1] / "web/src/lib/chances.json"
QUIET = [[1.0, 2.0, 1.0]]


def test_all_chances_add_up_to_one():
    speeds = np.array([[[4, 1, 0.5], [9, 2, 0.3], [15, 15, 0.2]]] * 3)
    total = chances([0, 2, 60], [20, 20, 60], speeds, minutes=60).sum(axis=1)
    assert total == pytest.approx(1, abs=1e-4)


def test_the_count_stays_between_empty_and_full():
    result = chances([1], [3], np.array([[[10.0, 10.0, 1.0]]]), 60)[0]
    count = 1 + np.arange(-REACH, REACH + 1)
    assert result[(count < 0) | (count > 3)].sum() == 0


def test_the_math_agrees_with_dice():
    """Plays the same half hour 100,000 times: 2 bikes, 4 riders leaving, 1 arriving."""
    dice = np.random.default_rng(0)
    bikes, clock = np.full(100_000, 2), dice.exponential(1 / 5, 100_000)
    while (clock < 1).any():
        step = np.where(dice.random(len(bikes)) < 4 / 5, -1, 1)
        bikes = np.where(clock < 1, np.clip(bikes + step, 0, 20), bikes)
        clock += dice.exponential(1 / 5, len(bikes))
    risk = 1 - chance_of("bike", 1, [2], [20], np.array([[[4.0, 1.0, 1.0]]]), 30)[0]
    assert risk == pytest.approx((bikes == 0).mean(), abs=0.006)


def test_asking_for_more_is_never_easier():
    answers = [chance_of("bike", n, [3], [20], [QUIET], 30)[0] for n in (1, 2, 3, 4)]
    assert answers == sorted(answers, reverse=True)


def test_every_station_can_have_its_own_waiting_time():
    together = chance_of("dock", 1, [18, 18], [20, 20], [QUIET, QUIET], np.array([10, 50]))
    apart = [chance_of("dock", 1, [18], [20], [QUIET], minutes)[0] for minutes in (10, 50)]
    assert together == pytest.approx(apart, abs=1e-6)


def shared_cases():
    """Questions and answers that the web app's own tests must get right too."""
    dice = np.random.default_rng(1)
    cases = []
    for _ in range(40):
        room = int(dice.integers(5, 70))
        shares = dice.dirichlet([2, 2, 1])
        speeds = np.column_stack([dice.uniform(0.05, 14, (3, 2)), shares]).round(4).tolist()
        case = {
            "want": str(dice.choice(["bike", "dock"])),
            "many": int(dice.integers(1, 4)),
            "minutes": int(dice.integers(1, 61)),
            "station": {"bikes": int(dice.integers(0, room + 1)), "room": room, "speeds": speeds},
        }
        now = case["station"]
        chance = chance_of(
            case["want"], case["many"], [now["bikes"]], [room], [speeds], case["minutes"]
        )
        cases.append({**case, "chance": round(float(chance[0]), 6)})
    return cases


def test_the_file_shared_with_the_web_app_is_up_to_date():
    if not SHARED.exists():
        SHARED.write_text(json.dumps(shared_cases()) + "\n")
    for saved, fresh in zip(json.loads(SHARED.read_text()), shared_cases(), strict=True):
        assert saved["station"] == fresh["station"]
        assert saved["chance"] == pytest.approx(fresh["chance"], abs=1e-5)
