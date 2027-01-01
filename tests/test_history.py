from datetime import timedelta

import numpy as np
import pandas as pd
from conftest import START, one_minute_readings, reading

from bike_finder.history import History
from bike_finder.services.recorder import quarter_of, save_quarter


def test_one_minute_readings_become_12_minute_steps(stations):
    """The models learned from 12-minute steps. Fed with every minute, the clues would explode."""
    history = History(stations)
    for time, table in one_minute_readings(stations, 200):
        history.add(time, table)
    bikes, _ = history.steps()
    assert bikes.index[-1] == history.times[-1]
    assert set(bikes.index.to_series().diff().dropna()) == {pd.Timedelta(minutes=12)}
    # 15 riders in 3 hours at most, one per step, and not 180
    assert history.clues_now()["moves_3h"].max() <= 15 * 12


def test_a_hole_in_the_recording_stays_a_hole(stations):
    history = History(stations)
    for time, table in one_minute_readings(stations, 180):
        if not 60 <= (time - START) / timedelta(minutes=1) < 120:
            history.add(time, table)
    gaps = history.steps()[0].index.to_series().diff().dropna()
    assert gaps.max() >= pd.Timedelta(minutes=48)


def test_closed_and_new_stations(stations):
    history = History(stations.iloc[:11])
    history.add(START, reading({"s0": 3, "s1": 4}))
    history.set_stations(stations)  # station s11 opens
    history.add(START + timedelta(minutes=12), reading({"s0": 2, "s11": 9}))
    clues = history.clues_now()
    assert clues["now"].to_dict() == {"s0": 2, "s11": 9}  # s1 is closed now
    assert clues.loc["s0", "change_12"] == -1
    assert np.isnan(clues.loc["s11", "change_12"])


def test_old_and_double_readings_are_ignored(stations):
    history = History(stations)
    assert history.add(START, reading({"s0": 3}))
    assert not history.add(START, reading({"s0": 3}))
    assert not history.add(START - timedelta(minutes=1), reading({"s0": 3}))


def test_a_restart_remembers_everything(stations, tmp_path):
    before, quarter = History(stations), []
    for time, table in one_minute_readings(stations, 75):
        before.add(time, table)
        if quarter and quarter_of(quarter[0][0]) != quarter_of(time):
            save_quarter(tmp_path, quarter)
            save_quarter(tmp_path, quarter)  # writing it twice changes nothing
            quarter = []
        quarter.append((time, table))
    save_quarter(tmp_path, quarter)

    after = History(stations)
    after.load(tmp_path, START + timedelta(minutes=75))
    assert after.times == [time.replace(microsecond=0) for time in before.times]
    pd.testing.assert_frame_equal(after.clues_now(), before.clues_now())
