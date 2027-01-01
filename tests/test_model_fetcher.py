"""The program that follows MLflow in Kubernetes, with a pretend MLflow."""

import json

import httpx
import pytest

from bike_finder.services.model_fetcher import Registry, follow, version_in


@pytest.fixture
def mlflow():
    """One version per run. `aliases` says which run is live."""
    aliases, asked = {"live": "run1"}, []

    def answer(request: httpx.Request) -> httpx.Response:
        question = request.url.params
        asked.append(request.url.path)
        if request.url.path.endswith("alias"):
            run = aliases.get(question["alias"])
            if run is None:
                text = "Registered model alias next not found."
                return httpx.Response(400, json={"message": text})
            notes = {"key": "notes", "value": json.dumps({"version": f"v-{run}"})}
            return httpx.Response(200, json={"model_version": {"run_id": run, "tags": [notes]}})
        if request.url.path.endswith("list"):
            files = [{"path": "model/about.json"}, {"path": "model/network.pt"}]
            return httpx.Response(200, json={"files": files})
        if question["path"].endswith("about.json"):
            return httpx.Response(200, json={"version": f"v-{question['run_id']}"})
        return httpx.Response(200, content=b"weights")

    registry = Registry("http://mlflow")
    registry.web = httpx.Client(base_url="http://mlflow", transport=httpx.MockTransport(answer))
    registry.aliases, registry.asked = aliases, asked
    return registry


def test_follows_the_live_version(mlflow, tmp_path):
    folder = tmp_path / "live" / "arrivals"
    follow(mlflow, "arrivals", "live", folder)
    assert version_in(folder) == "v-run1"
    assert (folder / "network.pt").read_bytes() == b"weights"

    mlflow.asked.clear()
    follow(mlflow, "arrivals", "live", folder)
    assert len(mlflow.asked) == 1  # nothing changed, so nothing is downloaded

    mlflow.aliases["live"] = "run2"
    follow(mlflow, "arrivals", "live", folder)
    assert version_in(folder) == "v-run2"


def test_a_version_that_stops_running_along_disappears(mlflow, tmp_path):
    folder = tmp_path / "next" / "arrivals"
    mlflow.aliases["next"] = "run3"
    follow(mlflow, "arrivals", "next", folder)
    assert version_in(folder) == "v-run3"
    del mlflow.aliases["next"]
    follow(mlflow, "arrivals", "next", folder)
    assert not folder.exists()


def test_keeps_the_model_when_mlflow_breaks(mlflow, tmp_path):
    folder = tmp_path / "live" / "arrivals"
    follow(mlflow, "arrivals", "live", folder)
    broken = httpx.MockTransport(lambda request: httpx.Response(500))
    mlflow.web = httpx.Client(base_url="http://mlflow", transport=broken)
    with pytest.raises(httpx.HTTPError):
        follow(mlflow, "arrivals", "live", folder)
    assert version_in(folder) == "v-run1"
