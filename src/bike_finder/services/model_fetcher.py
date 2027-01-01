"""Keeps the models in this folder equal to the ones in MLflow. Only Kubernetes needs it.

There, every pod has its own disk, and nobody can put a file on it. So this runs next to every
program that reads a model, and looks at MLflow twice a minute. "Put it live" on the page Models
therefore also reaches the cluster.

    python -m bike_finder.services.model_fetcher arrivals --once    before the program starts
    python -m bike_finder.services.model_fetcher arrivals           for as long as it runs
"""

import argparse
import json
import logging
import shutil
import signal
import tempfile
from pathlib import Path
from threading import Event

import httpx

from bike_finder.config import MODELS, Settings
from bike_finder.files import place

EVERY = 30  # seconds
log = logging.getLogger("model_fetcher")


class Registry:
    """The three questions we ask MLflow, without its large library."""

    def __init__(self, address: str):
        self.web = httpx.Client(base_url=address, timeout=20)

    def pointer(self, name: str, alias: str) -> tuple[str, str] | None:
        """Which version has this alias: our own name for it, and the run that made it."""
        answer = self.web.get(
            "/api/2.0/mlflow/registered-models/alias",
            params={"name": f"bikes-{name}", "alias": alias},
        )
        if answer.is_client_error and "alias" in answer.text.lower():
            return None  # nothing runs along right now
        answer.raise_for_status()
        found = answer.json()["model_version"]
        notes = next(tag["value"] for tag in found["tags"] if tag["key"] == "notes")
        return json.loads(notes)["version"], found["run_id"]

    def download(self, run: str, folder: Path) -> None:
        listed = self.web.get(
            "/api/2.0/mlflow/artifacts/list", params={"run_id": run, "path": "model"}
        )
        listed.raise_for_status()
        for file in listed.json()["files"]:
            answer = self.web.get("/get-artifact", params={"run_id": run, "path": file["path"]})
            answer.raise_for_status()
            (folder / Path(file["path"]).name).write_bytes(answer.content)


def version_in(folder: Path) -> str | None:
    about = folder / "about.json"
    return json.loads(about.read_text())["version"] if about.exists() else None


def follow(registry: Registry, name: str, alias: str, folder: Path) -> None:
    """Makes this folder hold the version with this alias, or nothing."""
    found = registry.pointer(name, alias)
    if found is None:
        shutil.rmtree(folder, ignore_errors=True)
    elif found[0] != version_in(folder):
        with tempfile.TemporaryDirectory() as fresh:
            registry.download(found[1], Path(fresh))
            place(Path(fresh), folder)
        log.info("%s %s is now %s", name, alias, found[0])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("models", nargs="*", default=MODELS)
    parser.add_argument("--once", action="store_true", help="stop as soon as there is a model")
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it reports every question
    stop = Event()
    for sign in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sign, lambda *_: stop.set())

    settings = Settings()
    registry = Registry(settings.mlflow)
    while not stop.is_set():
        try:
            for name in options.models:
                follow(registry, name, "live", settings.models_folder / name)
                follow(registry, name, "next", settings.next_folder / name)
        except httpx.HTTPError as problem:
            # MLflow is away. The versions we already have keep working.
            log.warning("MLflow does not answer: %s", problem)
        if options.once and all(version_in(settings.models_folder / n) for n in options.models):
            return
        stop.wait(5 if options.once else EVERY)


if __name__ == "__main__":
    main()
