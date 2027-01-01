"""What the page Models shows, asked from Dagster and MLflow over the network.

The app never changes a model itself. A button starts a job in Dagster, so every change is written
down there: who did what, when, and whether it worked.
"""

import json
from contextlib import suppress
from datetime import UTC, datetime
from typing import Literal

import httpx
from pydantic import BaseModel

from bike_finder.config import MODELS, Settings
from bike_finder.judge import judge
from bike_finder.retraining import new_hours
from bike_finder.store import Store

STEPS = ("check", "train", "compare", "save")
State = Literal["waiting", "running", "done", "failed"]
STATES: dict[str, State] = {
    "SUCCESS": "done",
    "FAILURE": "failed",
    "CANCELED": "failed",
    "STARTED": "running",
    "STARTING": "running",
    "CANCELING": "running",
    "IN_PROGRESS": "running",
}

# Two web addresses for the same program: ours, inside Docker, and the one that works in a browser
IN_BROWSER = {"dagster": "http://localhost:3080", "mlflow": "http://localhost:5065"}

RUNS = """
query ($limit: Int!) {
  runsOrError(limit: $limit) {
    ... on Runs { results {
      runId jobName status creationTime startTime endTime
      stepStats { stepKey status }
      runConfig
    } }
  }
}"""
PROBLEM = """
query ($run: ID!) {
  logsForRun(runId: $run) {
    ... on EventConnection { events {
      ... on ExecutionStepFailureEvent { error { message errorChain { error { message } } } }
    } }
  }
}"""
START = """
mutation ($job: String!, $config: RunConfigData!) {
  launchRun(executionParams: {
    selector: {
      repositoryLocationName: "bike_finder.pipeline"
      repositoryName: "__repository__"
      jobName: $job
    }
    runConfigData: $config
  }) {
    __typename
    ... on LaunchRunSuccess { run { runId } }
    ... on PythonError { message }
    ... on RunConfigValidationInvalid { errors { message } }
  }
}"""


class Marks(BaseModel):
    right: float  # % of the strongest warnings that came true
    found: float  # % of the stations that ran out and got a warning
    honesty_error: float


class Test(BaseModel):
    """The comparison before a version may run along."""

    new: Marks
    live: Marks | None  # the version that was live then. The first version had none
    since: str
    until: str
    passed: bool
    why: str


class Hidden(BaseModel):
    """The comparison while it runs along, on the live city."""

    hours: float
    moments: int
    new: Marks
    live: Marks


class Version(BaseModel):
    number: int
    made_at: datetime
    learned_from: str
    learned_until: str
    examples: int
    state: Literal["live", "next", "was live", "did not pass", "not used"]
    live_since: datetime | None
    test: Test
    link: str


class ModelStory(BaseModel):
    name: str
    in_use: str | None  # what the predictor said it uses, at the last reading
    switching: bool  # MLflow already says otherwise: the predictor follows at the next reading
    versions: list[Version]  # newest first
    hidden: Hidden | None


class Run(BaseModel):
    id: str
    job: str
    about: str | None  # "arrivals version 3", for a job that is about one version
    state: State
    started: datetime
    ended: datetime | None
    steps: dict[str, State]
    problem: str | None
    link: str


class Studio(BaseModel):
    dagster: str | None  # the address, or nothing when it is off
    mlflow: str | None
    # Recorded since the newest version was made. Nothing, where the readings are not at hand: the
    # app in Kubernetes can switch versions, but the training uses the readings on the computer
    hours: float | None
    hours_needed: float
    models: list[ModelStory]
    runs: list[Run]


class Off(Exception):
    """Dagster or MLflow does not answer."""


class StudioDoor:
    def __init__(self, settings: Settings, store: Store):
        self.settings, self.store = settings, store
        self.web = httpx.Client(timeout=5)
        self._hidden: dict[tuple, Hidden | None] = {}

    # ---------- Dagster ----------

    def ask_dagster(self, query: str, **variables) -> dict:
        try:
            answer = self.web.post(
                f"{self.settings.dagster}/graphql", json={"query": query, "variables": variables}
            )
            answer.raise_for_status()
            return answer.json()["data"]
        except (httpx.HTTPError, ValueError, KeyError) as problem:
            raise Off("Dagster is off. Start it with `make studio`.") from problem

    def start(self, job: str, config: dict | None = None) -> str:
        """Starts a job. Returns its number in Dagster."""
        answer = self.ask_dagster(START, job=job, config=config or {})["launchRun"]
        if answer["__typename"] != "LaunchRunSuccess":
            raise ValueError(f"Dagster did not start it: {answer}")
        return answer["run"]["runId"]

    def runs(self, limit: int = 8) -> list[Run]:
        found = self.ask_dagster(RUNS, limit=limit)["runsOrError"]["results"]
        return [self._run(run) for run in found]

    def _run(self, run: dict) -> Run:
        state = STATES.get(run["status"], "waiting")
        config = next(iter((run["runConfig"] or {}).get("ops", {}).values()), {}).get("config")
        about = None
        if config:
            number = f" version {config['version']}" if "version" in config else ""
            about = f"{config['model']}{number}"
        return Run(
            id=run["runId"],
            job=run["jobName"],
            about=about,
            state=state,
            started=datetime.fromtimestamp(run["startTime"] or run["creationTime"], UTC),
            ended=run["endTime"] and datetime.fromtimestamp(run["endTime"], UTC),
            steps=steps(run["stepStats"], state) if run["jobName"] == "retrain" else {},
            problem=self._problem(run["runId"]) if state == "failed" else None,
            link=f"{IN_BROWSER['dagster']}/runs/{run['runId']}",
        )

    def _problem(self, run: str) -> str:
        events = self.ask_dagster(PROBLEM, run=run)["logsForRun"].get("events", [])
        for event in events:
            if error := event.get("error"):
                chain = [error, *(link["error"] for link in error["errorChain"])]
                # "dagster...Failure: There are 2 hours of new readings." Only the end is for people
                return chain[-1]["message"].strip().split(": ", 1)[-1][:300]
        return "It was stopped before it was done."

    # ---------- MLflow ----------

    def ask_mlflow(self, path: str, **question) -> dict:
        try:
            address = f"{self.settings.mlflow}/api/2.0/mlflow/{path}"
            answer = self.web.get(address, params=question)
            answer.raise_for_status()
            return answer.json()
        except (httpx.HTTPError, ValueError) as problem:
            raise Off("MLflow is off. Start it with `make studio`.") from problem

    def versions(self) -> dict[str, list[tuple[Version, dict]]]:
        """Every version, newest first, with the notes that were saved next to it."""
        models = self.ask_mlflow("registered-models/search").get("registered_models", [])
        aliases = {
            model["name"]: {int(a["version"]): a["alias"] for a in model.get("aliases", [])}
            for model in models
        }
        return {
            name: [
                version_of(found, aliases[f"bikes-{name}"])
                for found in sorted(
                    self.ask_mlflow(
                        "model-versions/search", filter=f"name='bikes-{name}'", max_results=200
                    ).get("model_versions", []),
                    key=lambda found: -int(found["version"]),
                )
            ]
            for name in MODELS
            if f"bikes-{name}" in aliases
        }

    # ---------- Our own database ----------

    def hidden(self, name: str, version: str) -> Hidden | None:
        """Adds up what the live and the hidden version said. New only when a check came in."""
        key = (name, version, self.store.newest_check(name))
        if key not in self._hidden:
            both = self.store.side_by_side(name, version)
            self._hidden = {old: v for old, v in self._hidden.items() if old[0] != name}
            self._hidden[key] = side_by_side(both) if both else None
        return self._hidden[key]

    # ---------- Everything together ----------

    def everything(self, in_use: dict[str, str | None]) -> Studio:
        settings = self.settings
        runs, versions, dagster, mlflow = [], {}, None, None
        with suppress(Off):  # the page then says so
            runs, dagster = self.runs(), IN_BROWSER["dagster"]
        with suppress(Off):
            versions, mlflow = self.versions(), IN_BROWSER["mlflow"]
        stories, newest = [], []
        for name, found in versions.items():
            stories.append(self._story(name, found, in_use.get(name)))
            newest += [notes["data_until"] for _, notes in found]
        since = max(map(datetime.fromisoformat, newest), default=None)
        return Studio(
            dagster=dagster,
            mlflow=mlflow,
            hours=self._hours(since),
            hours_needed=settings.enough_hours,
            models=stories,
            runs=runs,
        )

    def _hours(self, since: datetime | None) -> float | None:
        if not self.settings.readings_folder.parent.exists():
            return None
        return new_hours(self.settings.readings_folder, since) if since else 0

    def _story(self, name: str, found: list[tuple[Version, dict]], in_use) -> ModelStory:
        versions = [version for version, _ in found]
        ids = {version.number: notes["version"] for version, notes in found}
        live = next((ids[v.number] for v in versions if v.state == "live"), None)
        following = next((ids[v.number] for v in versions if v.state == "next"), None)
        return ModelStory(
            name=name,
            in_use=in_use,
            switching=bool(in_use and live and in_use != live),
            versions=versions,
            hidden=self.hidden(name, following) if following else None,
        )


def steps(stats: list[dict], run: State) -> dict[str, State]:
    """Seven steps in Dagster are four on the page: both models are trained one after the other."""
    groups: dict[str, list[State]] = {step: [] for step in STEPS}
    for stat in stats:
        groups[stat["stepKey"].split("_")[0]].append(STATES.get(stat["status"], "waiting"))
    result: dict[str, State] = {}
    for step, states in groups.items():
        expected = 1 if step == "check" else len(MODELS)
        if "failed" in states:
            result[step] = "failed"
        elif states.count("done") == expected:
            result[step] = "done"
        elif states and run == "running":
            result[step] = "running"
        else:
            result[step] = "waiting"
    return result


def version_of(found: dict, aliases: dict[int, str]) -> tuple[Version, dict]:
    tags = {tag["key"]: tag["value"] for tag in found.get("tags", [])}
    notes, number = json.loads(tags["notes"]), int(found["version"])
    test, alias = notes["test"], aliases.get(number)
    if alias in ("live", "next"):
        state = alias
    elif "live_since" in tags:
        state = "was live"
    else:
        state = "not used" if test["passed"] else "did not pass"
    version = Version(
        number=number,
        **{key: notes[key] for key in ("made_at", "learned_from", "learned_until", "examples")},
        state=state,
        live_since=tags.get("live_since"),
        test=Test(
            new=test["new"],
            live=test.get("live"),
            since=test["from"],
            until=test["until"],
            passed=test["passed"],
            why=test["why"],
        ),
        link=f"{IN_BROWSER['mlflow']}/#/models/{found['name']}/versions/{number}",
    )
    return version, notes


def side_by_side(both: dict) -> Hidden | None:
    empty, had_bike = both["later"] == 0, both["bikes"] > 0
    if had_bike.sum() < 100:  # the riskiest 1% would not even be one station
        return None
    return Hidden(
        hours=both["hours"],
        moments=len(empty),
        new=Marks(**judge(both["hidden"], empty, had_bike)),
        live=Marks(**judge(both["live"], empty, had_bike)),
    )
