"""The page Models, with a pretend Dagster and MLflow."""

import json
from types import SimpleNamespace

import httpx
import pytest
from conftest import START

from bike_finder.studio import steps

pytest_plugins = ["test_api"]
OUR_PAGE = {"X-Bike-Finder": "1", "Host": "localhost:8065"}
MARKS = {"right": 38, "found": 27, "honesty_error": 17.7, "says": 4, "happened": 4}


def version(number, until="2026-10-31T23:59:59-04:00", passed=True, **tags):
    notes = {
        "version": f"id-{number}",
        "made_at": START.isoformat(),
        "learned_from": "2026-09-18",
        "learned_until": "2026-10-31",
        "examples": 100,
        "data_until": until,
        "test": {
            "new": MARKS, "passed": passed, "why": "", "from": "2026-10-11", "until": "2026-10-31"
        },
    }  # fmt: skip
    tags["notes"] = json.dumps(notes)
    tags = [{"key": key, "value": value} for key, value in tags.items()]
    return {"name": "bikes-arrivals", "version": str(number), "tags": tags}


@pytest.fixture
def tools(app, tmp_path, monkeypatch):
    """What Dagster and MLflow answer. `started` collects the jobs the app wanted."""

    (tmp_path / "live").mkdir(exist_ok=True)  # where the recorder would write
    since = START.isoformat()
    versions = [
        version(1, live_since=since),
        version(2, live_since=since),
        version(3),
        version(4, passed=False),
    ]
    tools = SimpleNamespace(on=True, started=[], versions=versions)

    def answer(request: httpx.Request) -> httpx.Response:
        if not tools.on:
            raise httpx.ConnectError("off")
        if request.url.path.endswith("registered-models/search"):
            aliases = [{"alias": "live", "version": "2"}, {"alias": "next", "version": "3"}]
            return httpx.Response(
                200, json={"registered_models": [{"name": "bikes-arrivals", "aliases": aliases}]}
            )
        if request.url.path.endswith("model-versions/search"):
            return httpx.Response(200, json={"model_versions": tools.versions})
        asked = json.loads(request.content)
        if "launchRun" in asked["query"]:
            tools.started.append((asked["variables"]["job"], asked["variables"]["config"]))
            started = {"__typename": "LaunchRunSuccess", "run": {"runId": "r1"}}
            return httpx.Response(200, json={"data": {"launchRun": started}})
        return httpx.Response(200, json={"data": {"runsOrError": {"results": []}}})

    door = app.app.state.sources.studio
    door.web = httpx.Client(transport=httpx.MockTransport(answer))
    return tools


def test_shows_what_became_of_every_version(app, tools):
    app.fake.services = {b"predictor_arrivals": json.dumps({"version": "id-1"})}
    answer = app.get("/api/studio").json()
    (arrivals,) = answer["models"]
    assert [(v["number"], v["state"]) for v in arrivals["versions"]] == [
        (4, "did not pass"), (3, "next"), (2, "live"), (1, "was live")
    ]  # fmt: skip
    assert arrivals["switching"]  # MLflow says 2, and the predictor still uses 1
    assert (answer["hours"], answer["hours_needed"]) == (0, 168)


def test_works_without_the_tools(app, tools):
    tools.on = False
    answer = app.get("/api/studio")
    assert answer.status_code == 200
    assert answer.json()["dagster"] is None
    pressed = app.post("/api/studio/arrivals/live/3", headers=OUR_PAGE)
    assert pressed.status_code == 503
    assert "is off" in pressed.json()["detail"]


def test_a_button_starts_a_job_that_dagster_understands(app, tools):
    dagster = pytest.importorskip("dagster")
    from bike_finder import pipeline

    assert app.post("/api/studio/arrivals/live/3", headers=OUR_PAGE).status_code == 200
    assert app.post("/api/studio/arrivals/live/1", headers=OUR_PAGE).status_code == 200  # back
    assert app.post("/api/studio/arrivals/stop", headers=OUR_PAGE).status_code == 200
    assert [job for job, _ in tools.started] == ["go_live", "go_live", "stop_running_along"]
    for job, config in tools.started:
        assert dagster.validate_run_config(getattr(pipeline, job), config)


@pytest.mark.parametrize("number", [2, 4])
def test_a_version_that_did_not_pass_cannot_go_live(app, tools, number):
    assert app.post(f"/api/studio/arrivals/live/{number}", headers=OUR_PAGE).status_code == 409
    assert app.post("/api/studio/arrivals/live/99", headers=OUR_PAGE).status_code == 404
    assert tools.started == []


def test_a_copy_without_readings_cannot_train(app, tools, tmp_path):
    (tmp_path / "live").rmdir()  # as in Kubernetes
    answer = app.get("/api/studio").json()
    assert answer["hours"] is None
    assert answer["models"]  # but it does show the versions
    assert app.post("/api/studio/train", headers=OUR_PAGE).status_code == 409


def test_training_waits_for_new_readings(app, tools, tmp_path):
    answer = app.post("/api/studio/train", headers=OUR_PAGE)
    assert answer.status_code == 409
    assert "0 hours of new readings" in answer.json()["detail"]
    folder = tmp_path / "live" / "readings" / "2026-12-31"
    folder.mkdir(parents=True)
    for quarter in range(96 * 7):
        # Seven days, all put under one date: only the number of files counts here
        (folder.parent / f"2026-12-{1 + quarter // 96:02}").mkdir(exist_ok=True)
        name = f"{quarter % 96 // 4:02}{quarter % 4 * 15:02}+0000.parquet"
        (folder.parent / f"2026-12-{1 + quarter // 96:02}" / name).touch()
    assert app.post("/api/studio/train", headers=OUR_PAGE).status_code == 200
    assert tools.started == [("retrain", {})]


@pytest.mark.parametrize(
    "headers",
    [{"Host": "localhost:8065"}, {**OUR_PAGE, "Host": "somebody-else.example"}],
    ids=["another website", "another address"],
)
def test_other_websites_cannot_press_the_buttons(app, tools, headers):
    assert app.post("/api/studio/arrivals/live/3", headers=headers).status_code == 403
    assert tools.started == []


def test_seven_steps_in_dagster_are_four_on_the_page():
    def stats(**done):
        return [{"stepKey": key, "status": status} for key, status in done.items()]

    half = stats(check_readings="SUCCESS", train_arrivals="SUCCESS", compare_arrivals="IN_PROGRESS")
    assert steps(half, "running") == {
        "check": "done", "train": "running", "compare": "running", "save": "waiting"
    }  # fmt: skip
    broken = stats(check_readings="FAILURE", train_arrivals="SKIPPED")
    assert steps(broken, "failed")["check"] == "failed"
    assert steps(broken, "failed")["train"] == "waiting"
