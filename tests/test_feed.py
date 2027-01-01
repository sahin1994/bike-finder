from datetime import UTC, datetime, timedelta

import pytest

from bike_finder.feed import BadReading, read_stations, read_status

NOW = datetime(2026, 12, 31, 12, tzinfo=UTC)


def station(i, **changes):
    normal = {"is_installed": 1, "is_renting": 1, "is_returning": 1}
    counts = {"num_bikes_available": 5, "num_docks_available": 10}
    return {"station_id": f"s{i}", **normal, **counts, **changes}


def answer(stations, minutes_old=1):
    time = NOW - timedelta(minutes=minutes_old)
    return {"last_updated": int(time.timestamp()), "data": {"stations": stations}}


CITY = [station(i) for i in range(2000)]


def test_reads_the_bikes_of_open_stations():
    closed = [station("closed", is_renting=0, num_bikes_available=0)]
    time, table = read_status(answer(CITY + closed), NOW)
    assert time == NOW - timedelta(minutes=1)
    assert len(table) == 2000
    assert table.column_names == ["station_id", "bikes", "docks"]


@pytest.mark.parametrize(
    ("bad", "why"),
    [
        (answer(CITY, minutes_old=45), "the reading is from"),
        (answer(CITY[:500]), "only 500 of 500"),
        (answer(CITY[:1200] + [station(i, is_renting=0) for i in range(3000)]), "only 1200"),
        (answer([*CITY, station("x", num_bikes_available=-1)]), "fewer than 0"),
        (answer([*CITY, station(1)]), "twice"),
    ],
)
def test_refuses_numbers_that_cannot_be_right(bad, why):
    with pytest.raises(BadReading, match=why):
        read_status(bad, NOW)


def test_skips_stations_without_docks():
    normal = {"station_id": "a", "name": "A", "lat": 40.7, "lon": -74.0, "capacity": 20}
    listed = {"data": {"stations": [normal, {**normal, "station_id": "b", "capacity": 0}]}}
    assert read_stations(listed) == [("a", "A", 40.7, -74.0, 20)]
