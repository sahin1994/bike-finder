"""A rehearsal of the retraining, on real days, without touching the live models.

It pretends that today is October 31. The first version learned until October 17, and the two weeks
after it come in as if our own recorder had saved them. Then everything must happen by itself:
Dagster notices the new readings, trains, compares and saves.

    uv run python scripts/rehearse.py          about 10 minutes
    uv run python scripts/rehearse.py --keep   leaves its own Dagster (3081) and MLflow (5066) on
"""

import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parents[1]
REAL, FOLDER = ROOT / "data", ROOT / "data" / "rehearsal"
SPLIT = "2026-10-18"
PLACE = {
    "BF_DATA": str(FOLDER),
    "BF_MLFLOW_PORT": "5066",
    "BF_MLFLOW": "http://127.0.0.1:5066",
    "BF_DAGSTER_PORT": "3081",
    "BF_DAGSTER": "http://127.0.0.1:3081",
}


def split_the_archive() -> None:
    """The first part stays an archive. The second part becomes files of the recorder."""
    shutil.rmtree(FOLDER, ignore_errors=True)
    (FOLDER / "clean").mkdir(parents=True)
    shutil.copy(REAL / "clean" / "stations.parquet", FOLDER / "clean")
    readings = pd.read_parquet(REAL / "clean" / "readings.parquet")
    old = readings["time"] < SPLIT
    readings[old].to_parquet(FOLDER / "clean" / "readings.parquet")
    new = readings[~old].astype({"bikes": "int16", "docks": "int16"})
    new["time"] = new["time"].dt.tz_convert("UTC")
    for quarter, part in new.groupby(new["time"].dt.floor("15min")):
        path = FOLDER / "live" / "readings" / f"{quarter:%Y-%m-%d}" / f"{quarter:%H%M%z}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        part.to_parquet(path, index=False)


def first_version(name: str) -> str:
    from bike_finder import train
    from bike_finder.examples import make_examples

    data = make_examples(FOLDER / "clean")
    rows = np.arange(len(data.clues))
    real = json.loads((REAL / "models" / "live" / name / "about.json").read_text())
    if name == "arrivals":
        model = train.train_arrivals(data, rows)
    else:
        model = train.train_lightgbm(data, rows, trees=real["trees"])
    model.about["scores"] = real["scores"]  # of the recipe, see docs/models.md
    model.save(FOLDER / "models" / "live" / name)
    return f"{name}: the first version learned until {model.about['learned_until']}"


def main() -> None:
    os.environ.update(PLACE)
    studio = [sys.executable, str(ROOT / "scripts" / "studio.py")]
    subprocess.run([*studio, "stop"], check=True)
    split_the_archive()
    # Two processes: PyTorch and LightGBM crash together
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
        for done in pool.map(first_version, ["arrivals", "lightgbm"]):
            print(done, flush=True)
    subprocess.run([*studio, "start"], check=True)

    from bike_finder.config import Settings
    from bike_finder.store import Store
    from bike_finder.studio import StudioDoor

    settings = Settings()
    store = Store(settings.database)
    door = StudioDoor(settings, store)
    print("Dagster should notice the new readings by itself.", flush=True)
    before = None
    while not (runs := door.runs()) or runs[0].state in ("waiting", "running"):
        if runs and runs[0].steps != before:
            before = runs[0].steps
            print(f"{time.strftime('%H:%M:%S')}  {before}", flush=True)
        time.sleep(3)
    print(runs[0].state, runs[0].problem or "")
    for name, versions in door.versions().items():
        for version, _ in versions:
            print(name, version.number, version.state, version.test.model_dump_json())
    store.close()
    if "--keep" not in sys.argv:
        subprocess.run([*studio, "stop"], check=True)


if __name__ == "__main__":
    main()
