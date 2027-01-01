"""MLflow remembers every version of both models: its files, what it learned from, its scores.

Two names point at a version, and MLflow calls them aliases:
    live   answers in the app now (or, for LightGBM, checks the answers)
    next   passed the test and runs along, hidden

    uv run python -m bike_finder.registry    saves the first live models as version 1
"""

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

# Give up after a few seconds if MLflow is off, instead of after minutes
os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "2")
os.environ.setdefault("MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR", "false")

from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from bike_finder.config import MODELS, Settings

EXPERIMENT = "bike-finder"
SCORES = ("right", "found", "honesty_error")


def title(name: str) -> str:
    return f"bikes-{name}"


class Registry:
    def __init__(self, url: str):
        self.client = MlflowClient(tracking_uri=url)

    def save(self, name: str, folder: Path, result: dict) -> int:
        """Keeps the files and the scores, and returns the number of the new version."""
        about = json.loads((folder / "about.json").read_text())
        facts = {
            key: about[key]
            for key in ("version", "learned_from", "learned_until", "examples", "data_until")
        }
        run = self.client.create_run(self.experiment(), run_name=f"{name} {about['version']}")
        run_id = run.info.run_id
        for key, value in {"model": name, **facts}.items():
            self.client.log_param(run_id, key, value)
        for who in ("new", "live"):
            for score in SCORES:
                if who in result:
                    self.client.log_metric(run_id, f"{who}_{score}", result[who][score])
        self.client.log_artifacts(run_id, str(folder), "model")
        self.client.set_terminated(run_id)

        # The app reads this one note, so it needs no second question per version
        notes = {**facts, "made_at": f"{datetime.now(UTC).isoformat()}", "test": result}
        version = self.client.create_model_version(
            title(name), f"{run.info.artifact_uri}/model", run_id, tags={"notes": json.dumps(notes)}
        )
        return int(version.version)

    def fetch(self, name: str, version: int, folder: Path) -> Path:
        """Downloads the files of one version."""
        found = self.client.get_model_version(title(name), str(version))
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        return Path(self.client.download_artifacts(found.run_id, "model", str(folder)))

    def data_until(self) -> datetime:
        """The newest reading that any version has seen. A fair test needs newer ones."""
        notes = [
            json.loads(version.tags["notes"])
            for name in MODELS
            for version in self.client.search_model_versions(f"name='{title(name)}'")
        ]
        if not notes:
            raise LookupError("MLflow knows no version yet. Start the studio with `make studio`.")
        return max(datetime.fromisoformat(note["data_until"]) for note in notes)

    def point(self, name: str, alias: str, version: int) -> None:
        self.client.set_registered_model_alias(title(name), alias, str(version))
        if alias == "live":
            now = datetime.now(UTC).isoformat()
            self.client.set_model_version_tag(title(name), str(version), "live_since", now)

    def pointer(self, name: str, alias: str) -> int | None:
        try:
            return int(self.client.get_model_version_by_alias(title(name), alias).version)
        except MlflowException as problem:
            # Anything else, such as MLflow being off, is a different problem
            if problem.error_code not in ("RESOURCE_DOES_NOT_EXIST", "INVALID_PARAMETER_VALUE"):
                raise
            return None

    def unpoint(self, name: str, alias: str) -> None:
        if self.pointer(name, alias) is not None:
            self.client.delete_registered_model_alias(title(name), alias)

    def experiment(self) -> str:
        """The place in MLflow for our trainings. Made on first use."""
        makers = [lambda: self.client.create_experiment(EXPERIMENT)]
        for name in MODELS:
            makers.append(lambda name=name: self.client.create_registered_model(title(name)))
        for make in makers:
            try:
                make()
            except MlflowException as problem:
                if problem.error_code != "RESOURCE_ALREADY_EXISTS":
                    raise
        return self.client.get_experiment_by_name(EXPERIMENT).experiment_id


def save_first_versions(settings: Settings) -> None:
    """The models from `make train` were made without Dagster. They become version 1."""
    registry = Registry(settings.mlflow)
    registry.experiment()
    for name in MODELS:
        folder = settings.models_folder / name
        if registry.pointer(name, "live") is not None or not folder.exists():
            continue
        about = json.loads((folder / "about.json").read_text())
        if "data_until" not in about:
            # Up to midnight in New York, just after the last day it learned from
            about["data_until"] = f"{about['learned_until']}T23:59:59-04:00"
            (folder / "about.json").write_text(json.dumps(about))
        test = {"new": about["scores"]["all clues"], "passed": True, "why": "The first version."}
        test |= {"from": "2026-10-11", "until": "2026-10-31", "moments": 1_500_000}
        number = registry.save(name, folder, test)
        registry.point(name, "live", number)
        # It went live when it was made, not when MLflow heard about it
        made = datetime.strptime(about["version"], "%Y-%m-%d-%H%M").replace(tzinfo=UTC)
        registry.client.set_model_version_tag(
            title(name), str(number), "live_since", made.isoformat()
        )
        print(f"{name}: version {number} is live")


if __name__ == "__main__":
    save_first_versions(Settings())
