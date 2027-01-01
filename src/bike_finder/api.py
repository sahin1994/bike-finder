"""The web app and its API. It runs no AI model: it reads the newest speeds and does the math.

/api/city       all stations with their speeds, so the browser can answer any waiting time
/api/chance     one station, one waiting time, one answer (for other programs)
/api/record     how good the live predictions were
/api/pipeline   what every service did last
/api/studio     the versions of the models, and the trainings (from MLflow and Dagster)
"""

import json
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

from bike_finder.chain import chance_of
from bike_finder.config import MODELS, Settings
from bike_finder.messages import unpack
from bike_finder.services.predictor import CITY
from bike_finder.store import Store
from bike_finder.studio import Off, Studio, StudioDoor

WEB = Path(__file__).parents[2] / "web" / "dist"
ANSWERS = Counter("bikes_api_answers_total", "Answers given", ["path", "status"])
SPEED = Histogram(
    "bikes_api_seconds",
    "How long an answer takes",
    ["path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5),
)


# ---------- What the answers look like ----------


class Station(BaseModel):
    id: int
    name: str
    at: tuple[float, float]  # longitude, latitude
    bikes: int
    room: int  # bikes and free docks together
    speeds: list[tuple[float, float, float]]  # leaving, arriving (per 30 minutes), share


class City(BaseModel):
    reading: datetime
    version: str
    stations: list[Station]


class Chance(BaseModel):
    station: str
    reading: datetime
    minutes: int
    want: Literal["bike", "dock"]
    many: int
    chance: float


class Score(BaseModel):
    model: str
    wait: int
    moments: int
    warnings: int
    came_true: int
    ran_out: int
    honesty_error: float
    promises: list[tuple[float, float, int]]  # said %, happened %, how many


class Day(BaseModel):
    day: str
    model: str
    warnings: int
    came_true: int


class ReplayStation(BaseModel):
    name: str
    risk: float
    bikes: int
    later: int


class Replay(BaseModel):
    made_at: datetime
    wait: int
    stations: list[ReplayStation]


class Trained(BaseModel):
    name: str
    version: str
    learned_from: str
    learned_until: str
    scores: dict[str, dict[str, float]]  # on October 11 to 31, which it had not seen


class Record(BaseModel):
    since: str | None
    live: list[Score]
    days: list[Day]
    replay: Replay | None
    trained: list[Trained]


class Service(BaseModel):
    at: datetime  # when it last finished something
    reading: datetime  # the reading it worked on
    facts: dict[str, float | str]


class Started(BaseModel):
    run: str  # its number in Dagster


class Pipeline(BaseModel):
    services: dict[str, Service]


# ---------- Where the answers come from ----------


class Sources:
    """The database, Redis, and the newest city, unpacked once per reading."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.store = Store(settings.database)
        # Short waits: visitors should not notice when Redis is away
        self.redis = redis.Redis.from_url(
            settings.redis, socket_connect_timeout=0.5, socket_timeout=2
        )
        self._redis_rests_until = 0.0
        self.studio = StudioDoor(settings, self.store)
        self._packed, self._city = None, None
        self._stations = self.store.stations()

    def city(self) -> City:
        packed = self._newest()
        if packed is None:
            raise HTTPException(503, "There is no prediction yet. The first one takes a minute.")
        if packed != self._packed:
            self._city, self._packed = self._unpack(packed), packed
        return self._city

    def _newest(self) -> bytes | None:
        """When Redis is away, the last city is still a good answer. The page shows its age."""
        if time.monotonic() < self._redis_rests_until:
            return self._packed
        try:
            return self.redis.get(CITY) or self._packed
        except redis.RedisError:
            self._redis_rests_until = time.monotonic() + 5  # so not every visitor waits for it
            return self._packed

    def _unpack(self, packed: bytes) -> City:
        table, reading, notes = unpack(packed)
        rows = table.to_pylist()
        if not {row["station_id"] for row in rows} <= set(self._stations.index):
            self._stations = self.store.stations()  # a new station opened
        facts = self._stations.to_dict("index")
        stations = []
        for row in rows:
            fact = facts[row["station_id"]]
            speeds = np.round(np.reshape(row["speeds"], (-1, 3)), 4).tolist()
            stations.append(
                Station(
                    id=fact["number"],
                    name=fact["name"],
                    at=(round(fact["longitude"], 5), round(fact["latitude"], 5)),
                    bikes=row["bikes"],
                    room=row["bikes"] + row["docks"],
                    speeds=speeds,
                )
            )
        return City(reading=reading, version=notes["version"], stations=stations)

    def services(self) -> dict[str, dict]:
        """What every service wrote down when it last finished something."""
        try:
            notes = self.redis.hgetall("services")
        except redis.RedisError as problem:
            raise HTTPException(503, "Redis does not answer right now.") from problem
        return {name.decode(): json.loads(note) for name, note in notes.items()}

    def trained(self) -> list[Trained]:
        paths = sorted(self.settings.models_folder.glob("*/about.json"))
        return [Trained.model_validate(json.loads(path.read_text())) for path in paths]


def add_up(rows: list[dict]) -> Score:
    """Combines the scores of several days."""
    buckets = np.sum([row["buckets"] for row in rows], axis=0)
    total = {
        name: sum(row[name] for row in rows)
        for name in rows[0]
        if name in Score.model_fields and name not in ("model", "wait")
    }
    return Score(
        model=rows[0]["model"],
        wait=rows[0]["wait"],
        **total,
        honesty_error=1000 * sum(row["squared_error"] for row in rows) / total["moments"],
        promises=[
            (round(100 * said / count, 1), round(100 * empty / count, 1), int(count))
            for count, said, empty in buckets
            if count
        ],
    )


def sources(request: Request) -> Sources:
    return request.app.state.sources


From = Annotated[Sources, Depends(sources)]
ModelName = Literal["arrivals", "lightgbm"]


def from_our_page(request: Request, x_bike_finder: Annotated[str | None, Header()] = None) -> None:
    """Buttons only work from our own page. Another website, open in the same browser, cannot send
    this header without asking first, and it cannot pretend to be this address."""
    if x_bike_finder is None or request.url.hostname not in ("localhost", "127.0.0.1"):
        raise HTTPException(403, "This only works from the Bike Finder page on this computer.")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def life(app: FastAPI):
        app.state.sources = Sources(settings)
        yield
        app.state.sources.store.close()

    app = FastAPI(
        title="Bike Finder", lifespan=life, docs_url="/api/docs", openapi_url="/api/openapi.json"
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)

    @app.middleware("http")
    async def count(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)
        with SPEED.labels(path).time() if path in PATHS else SPEED.labels("other").time():
            answer = await call_next(request)
        ANSWERS.labels(path if path in PATHS else "other", answer.status_code).inc()
        return answer

    @app.get("/api/city")
    def city(source: From, response: Response) -> City:
        response.headers["Cache-Control"] = "no-cache"
        return source.city()

    @app.get("/api/chance")
    def chance(
        source: From,
        station: Annotated[int, Query(description="The id from /api/city")],
        minutes: Annotated[int, Query(ge=1, le=60)],
        want: Literal["bike", "dock"] = "bike",
        many: Annotated[int, Query(ge=1, le=10)] = 1,
    ) -> Chance:
        now = source.city()
        found = next((s for s in now.stations if s.id == station), None)
        if found is None:
            raise HTTPException(404, "This station does not exist, or it is closed right now.")
        answer = chance_of(want, many, [found.bikes], [found.room], [found.speeds], minutes)
        return Chance(
            station=found.name,
            reading=now.reading,
            minutes=minutes,
            want=want,
            many=many,
            chance=round(float(answer[0]), 4),
        )

    @app.get("/api/record")
    def record(source: From) -> Record:
        rows = source.store.scores()
        groups: dict[tuple, list[dict]] = {}
        for row in rows:
            groups.setdefault((row["model"], row["wait"]), []).append(row)
        names = source.store.stations().set_index("number")["name"].to_dict()
        moment = source.store.moment("arrivals", 30, datetime.now(UTC) - timedelta(minutes=30))
        return Record(
            since=f"{rows[0]['day']}" if rows else None,
            live=[add_up(group) for group in groups.values()],
            days=[Day(**{**row, "day": f"{row['day']}"}) for row in rows if row["wait"] == 30],
            replay=replay(moment, names) if moment else None,
            trained=source.trained(),
        )

    @app.get("/api/pipeline")
    def pipeline(source: From) -> Pipeline:
        return Pipeline(
            services={
                name: Service(at=facts.pop("at"), reading=facts.pop("reading"), facts=facts)
                for name, facts in source.services().items()
            }
        )

    @app.get("/api/studio")
    def studio(source: From) -> Studio:
        services = source.services()
        in_use = {name: services.get(f"predictor_{name}", {}).get("version") for name in MODELS}
        return source.studio.everything(in_use)

    @app.post("/api/studio/train", dependencies=[Depends(from_our_page)])
    def train(source: From) -> Started:
        now = source.studio.everything({})
        if now.hours is None:
            raise HTTPException(409, "The readings for a training are on another computer.")
        if now.hours < now.hours_needed:
            raise HTTPException(
                409,
                f"There are {now.hours:.0f} hours of new readings, and it takes "
                f"{now.hours_needed:.0f}.",
            )
        if any(run.job == "retrain" and run.state in ("running", "waiting") for run in now.runs):
            raise HTTPException(409, "A training is already running.")
        return Started(run=source.studio.start("retrain"))

    @app.post("/api/studio/{model}/live/{version}", dependencies=[Depends(from_our_page)])
    def go_live(source: From, model: ModelName, version: int) -> Started:
        found = {v.number: v for v, _ in source.studio.versions().get(model, [])}
        if version not in found:
            raise HTTPException(404, "MLflow does not know this version.")
        if found[version].state in ("live", "did not pass", "not used"):
            raise HTTPException(
                409, "Only a version that runs along, or was live before, can go live."
            )
        config = {"model": model, "version": version}
        return Started(
            run=source.studio.start("go_live", {"ops": {"put_in_place": {"config": config}}})
        )

    @app.post("/api/studio/{model}/stop", dependencies=[Depends(from_our_page)])
    def stop_running_along(source: From, model: ModelName) -> Started:
        config = {"ops": {"remove": {"config": {"model": model}}}}
        return Started(run=source.studio.start("stop_running_along", config))

    @app.exception_handler(Off)
    async def off(request: Request, problem: Off) -> JSONResponse:
        return JSONResponse({"detail": str(problem)}, 503)

    @app.get("/ready", include_in_schema=False)
    def ready(source: From) -> dict:
        """May this copy of the app get visitors? Yes, as soon as it knows the city. It stays that
        way when Redis or the database is away: all copies would say no at the same moment, and
        people would see nothing at all."""
        source.city()
        return {"ready": True}

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    if WEB.exists():
        app.mount("/", StaticFiles(directory=WEB, html=True))
    return app


PATHS = {"/api/city", "/api/chance", "/api/record", "/api/pipeline", "/api/studio"}


def replay(moment: dict, names: dict[int, str], show: int = 24) -> Replay:
    """The riskiest stations of the newest prediction whose time has passed."""
    rows = zip(moment["stations"], moment["risk"], moment["bikes"], moment["later"], strict=True)
    had_bike = [row for row in rows if row[2] > 0 and row[3] is not None]
    worst = sorted(had_bike, key=lambda row: -row[1])[:show]
    return Replay(
        made_at=moment["made_at"],
        wait=30,
        stations=[
            ReplayStation(name=names[number], risk=round(risk, 3), bikes=bikes, later=later)
            for number, risk, bikes, later in worst
        ],
    )


if __name__ == "__main__":  # prints the description of the API, see `make types`
    print(json.dumps(create_app().openapi(), indent=1))
