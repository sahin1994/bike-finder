import json
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from conftest import START, one_minute_readings

from bike_finder import retraining
from bike_finder.config import HIDDEN, Settings
from bike_finder.retraining import NotReady


@pytest.fixture
def settings(tmp_path, stations):
    """An archive of one day, and three hours of our own readings in the recorder's files."""
    (tmp_path / "clean").mkdir()
    before = [START - timedelta(minutes=12 * n + 60) for n in range(120)]
    archive = pd.DataFrame(
        {
            "time": pd.DatetimeIndex(np.repeat(before, 12)).tz_convert("America/New_York"),
            "station_id": list(stations.index) * 120,
            "bikes": 8,
            "docks": 12,
        }
    )
    archive.astype({"time": "datetime64[us, America/New_York]"}).to_parquet(
        tmp_path / "clean" / "readings.parquet"
    )
    stations.to_parquet(tmp_path / "clean" / "stations.parquet")
    save_live(tmp_path, stations, 180)
    return Settings(data=tmp_path, enough_hours=2)


def save_live(folder, stations, minutes, change=lambda table: table):
    parts = []
    for time, reading in one_minute_readings(stations, minutes):
        parts.append(change(reading.to_pandas()).assign(time=pd.Timestamp(time)))
    rows = pd.concat(parts)
    for quarter, part in rows.groupby(rows["time"].dt.floor("15min")):
        name = f"{quarter:%Y-%m-%d}/{quarter:%H%M%z}.parquet"
        path = folder / "live" / "readings" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        part.to_parquet(path, index=False)


def test_joins_the_archive_with_one_live_reading_per_12_minutes(settings, stations):
    plan = retraining.gather(settings, stations, START - timedelta(hours=1))
    table = pd.read_parquet(settings.workshop / "readings.parquet")
    live = table[table["time"] >= START]["time"].drop_duplicates()
    assert len(live) == 15  # 3 hours
    assert live.diff().dropna().eq("12min").all()
    assert plan["readings"] == 120 + 15
    # The newest 30% is for the comparison
    assert pd.Timestamp(plan["test_from"]) == START.replace(second=0) + timedelta(hours=2)


def test_waits_until_there_is_enough_that_no_version_has_seen(settings, stations):
    with pytest.raises(NotReady, match="There are 1 hours of new readings"):
        retraining.gather(settings, stations, START + timedelta(minutes=119))


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda table: table.head(3), "A reading has 3 stations"),
        (lambda table: table.assign(bikes=5), "never changes"),
        (lambda table: table.assign(bikes=-1), "fewer than 0"),
    ],
)
def test_stops_on_broken_readings(settings, stations, change, reason):
    save_live(settings.data, stations, 180, change)
    with pytest.raises(NotReady, match=reason):
        retraining.gather(settings, stations, START - timedelta(hours=1))


@pytest.mark.parametrize(
    ("right", "error", "passed"),
    [(38, 17.7, True), (37.2, 17.75, True), (36.5, 17.6, False), (40, 18, False)],
)
def test_a_new_version_must_not_be_worse(right, error, passed):
    live = {"right": 38, "honesty_error": 17.7}
    assert retraining.verdict({"right": right, "honesty_error": error}, live)[0] is passed


def test_a_small_difference_is_not_called_better():
    live = {"right": 40.6, "honesty_error": 20.60}
    assert "about as well" in retraining.verdict({"right": 40.9, "honesty_error": 20.56}, live)[1]
    assert "better" in retraining.verdict({"right": 42, "honesty_error": 20.6}, live)[1]


def write_model(folder, version):
    folder.mkdir(parents=True)
    (folder / "about.json").write_text(json.dumps({"version": version}))


def test_a_model_folder_is_swapped_as_a_whole(tmp_path):
    write_model(tmp_path / "a", "new")
    write_model(tmp_path / "live" / "arrivals", "old")
    (tmp_path / "live" / "arrivals" / "leftover").touch()
    retraining.place(tmp_path / "a", tmp_path / "live" / "arrivals")
    assert [p.name for p in (tmp_path / "live").iterdir()] == ["arrivals"]
    assert [p.name for p in (tmp_path / "live" / "arrivals").iterdir()] == ["about.json"]


class FakeModel:
    def __init__(self, about):
        self.about = about


def test_the_predictor_notices_a_new_version_and_an_empty_place(tmp_path, monkeypatch):
    from bike_finder.services import predictor

    monkeypatch.setattr(
        predictor,
        "load_model",
        lambda _, folder: FakeModel(json.loads((folder / "about.json").read_text())),
    )
    place = predictor.Place("arrivals", tmp_path / "next")
    assert place.newest() is None
    write_model(tmp_path / "one", "1")
    retraining.place(tmp_path / "one", tmp_path / "next" / "arrivals")
    first = place.newest()
    assert first.about["version"] == "1"
    assert place.newest() is first  # not loaded again at every reading
    write_model(tmp_path / "two", "2")
    retraining.place(tmp_path / "two", tmp_path / "next" / "arrivals")
    assert place.newest().about["version"] == "2"
    retraining.shutil.rmtree(tmp_path / "next" / "arrivals")
    assert place.newest() is None


def test_a_broken_hidden_version_does_not_disturb_the_app():
    from bike_finder.services.predictor import run_along

    class Service:
        seen = None

        def problem(self, kind, what):
            self.seen = (kind, str(what))

    class Broken:
        name = "arrivals"

        def newest(self):
            raise OSError("half a file")

    service = Service()
    run_along(service, None, Broken(), START, None)
    assert service.seen == ("hidden version", "half a file")


def test_compares_only_the_same_moments_of_this_version(store):
    store.save_stations([(f"s{i}", f"Street {i}", 40.7, -74.0, 20) for i in range(3)])
    numbers = store.stations()["number"].tolist()

    def save(model, version, minute, later):
        when = START + timedelta(minutes=minute)
        store.save_prediction(model, version, 30, when, numbers, [1, 2, 3], [0.9, 0.1, 0.2])
        slot = store.due(when + timedelta(minutes=30))[-1]["slot"]
        store.save_outcome(slot, model, 30, later)

    save("arrivals", "1", 0, [0, 2, None])
    save("arrivals" + HIDDEN, "2", 0, [0, 2, None])
    save("arrivals", "1", 12, [0, 0, 0])  # the hidden version has no answer here
    save("arrivals", "1", 24, [0, 0, 0])
    save("arrivals" + HIDDEN, "an older one", 24, [0, 0, 0])

    both = store.side_by_side("arrivals", "2")
    assert both["later"].tolist() == [0, 2]  # the third station was closed
    assert both["hours"] == pytest.approx(0.2)
    assert store.side_by_side("arrivals", "3") is None
