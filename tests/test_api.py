import json
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from conftest import SERVER, START, reading
from fastapi.testclient import TestClient

from bike_finder import api
from bike_finder.chain import chance_of
from bike_finder.config import Settings
from bike_finder.services.checker import check
from bike_finder.services.predictor import for_the_app

SPEEDS = np.array([[[4, 1, 0.7], [8, 2, 0.2], [1, 1, 0.1]]] * 2, dtype="float32")


class FakeRedis:
    def __init__(self):
        self.city, self.services, self.on = None, {}, True

    def get(self, _):
        if not self.on:
            raise api.redis.ConnectionError
        return self.city

    def hgetall(self, _):
        return self.services


@pytest.fixture
def app(store, tmp_path, monkeypatch):
    """The real API and database, with a pretend Redis."""
    store.save_stations([(f"s{i}", f"Street {i}", 40.7, -74.0, 20) for i in range(3)])
    fake = FakeRedis()
    monkeypatch.setattr(api.redis.Redis, "from_url", lambda *_, **__: fake)
    settings = Settings(database=f"{SERVER}/bikes_test", data=tmp_path)
    with TestClient(api.create_app(settings)) as client:
        client.fake = fake
        yield client


def show_city(app):
    clues = pd.DataFrame({"now": [2, 5], "other": [18, 15]}, index=["s0", "s1"])
    app.fake.city = for_the_app(clues, SPEEDS, START, "v1")


def test_says_so_when_there_is_no_prediction_yet(app):
    answer = app.get("/api/city")
    assert answer.status_code == 503
    assert "no prediction yet" in answer.json()["detail"]


def test_the_city_has_everything_the_map_needs(app):
    show_city(app)
    city = app.get("/api/city").json()
    first = city["stations"][0]
    assert (first["name"], first["bikes"], first["room"]) == ("Street 0", 2, 20)
    assert first["at"] == [-74.0, 40.7]  # longitude first
    assert np.allclose(first["speeds"], SPEEDS[0], atol=1e-4)


def test_keeps_answering_when_redis_is_away(app):
    assert app.get("/ready").status_code == 503  # it knows no city yet
    show_city(app)
    assert app.get("/ready").status_code == 200
    app.fake.on = False
    assert app.get("/ready").status_code == 200
    assert len(app.get("/api/city").json()["stations"]) == 2


def test_one_chance(app):
    show_city(app)
    number = app.get("/api/city").json()["stations"][0]["id"]
    answer = app.get("/api/chance", params={"station": number, "minutes": 12}).json()
    expected = chance_of("bike", 1, [2], [20], SPEEDS[:1], 12)[0]
    assert answer["chance"] == pytest.approx(expected, abs=1e-3)
    assert app.get("/api/chance", params={"station": 999, "minutes": 12}).status_code == 404
    assert app.get("/api/chance", params={"station": number, "minutes": 0}).status_code == 422


def test_the_record_starts_empty_and_then_fills(app, store):
    assert app.get("/api/record").json() == {
        "since": None, "live": [], "days": [], "replay": None, "trained": []
    }  # fmt: skip
    numbers = store.stations()["number"].tolist()
    store.save_prediction("arrivals", "v1", 30, START, numbers, [1, 2, 3], [0.9, 0.1, 0.2])
    check(store, START + timedelta(minutes=30), reading({"s0": 0, "s1": 2, "s2": 3}))

    record = app.get("/api/record").json()
    assert record["live"][0]["moments"] == 3
    assert [90.0, 100.0, 1] in record["live"][0]["promises"]
    assert record["replay"]["stations"][0] == {
        "name": "Street 0", "risk": 0.9, "bikes": 1, "later": 0
    }  # fmt: skip


def test_the_pipeline_shows_what_every_service_did(app):
    note = {"at": START.isoformat(), "reading": START.isoformat(), "stations": 2442, "version": "a"}
    app.fake.services = {b"collector": json.dumps(note)}
    service = app.get("/api/pipeline").json()["services"]["collector"]
    assert service["facts"] == {"stations": 2442, "version": "a"}


def test_prometheus_can_read_the_numbers(app):
    app.get("/api/pipeline")
    text = app.get("/metrics").text
    assert 'bikes_api_answers_total{path="/api/pipeline",status="200"}' in text
