import numpy as np
import pandas as pd

from bike_finder.clues import HISTORY_CLUES, find_nearest, make_clues


def city(readings=900, stations=12):
    """Eight days with a reading every 12 minutes."""
    dice = np.random.default_rng(0)
    index = pd.date_range("2026-12-01", periods=readings, freq="12min", tz="America/New_York")
    steps = dice.integers(-1, 2, (readings, stations))
    bikes = pd.DataFrame(np.abs(8 + steps.cumsum(axis=0)) % 20, index=index).astype("float32")
    nearest = find_nearest(40.75 + 0.001 * np.arange(stations), np.full(stations, -73.99))
    return bikes, 20 - bikes, nearest


def test_no_clue_peeks_at_the_future():
    bikes, docks, nearest = city()
    everything = make_clues(bikes, docks, nearest)
    for moment in (300, 870):
        cut = make_clues(bikes.iloc[: moment + 1], docks.iloc[: moment + 1], nearest)
        for name, values in cut.items():
            np.testing.assert_allclose(
                values[-1], everything[name][moment], atol=1e-3, err_msg=name
            )


def test_a_fresh_start_only_misses_the_history():
    bikes, docks, nearest = city(readings=20)
    clues = make_clues(bikes, docks, nearest)
    blank = {name for name, values in clues.items() if np.isnan(values[-1]).all()}
    assert blank == set(HISTORY_CLUES) - {"none_24h"}


def test_nearest_goes_from_near_to_far_and_leaves_out_the_station_itself():
    nearest = find_nearest(np.array([40.70, 40.71, 40.73]), np.full(3, -73.99))
    assert nearest[:, :2].tolist() == [[1, 2], [0, 2], [1, 0]]
