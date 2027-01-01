"""Every setting in one place. Each can be changed with an environment variable, e.g. BF_KAFKA."""

import os
from dataclasses import dataclass, field
from pathlib import Path


def setting(name: str, default: str):
    return field(default_factory=lambda: os.environ.get(f"BF_{name}", default))


@dataclass(frozen=True)
class Settings:
    kafka: str = setting("KAFKA", "127.0.0.1:19092")
    redis: str = setting("REDIS", "redis://127.0.0.1:6380/0")
    database: str = setting("DATABASE", "postgresql://postgres:local-only@127.0.0.1:5435/bikes")
    data: Path = field(
        default_factory=lambda: Path(
            os.environ.get("BF_DATA", str(Path(__file__).parents[2] / "data"))
        )
    )
    feed: str = setting("FEED", "https://gbfs.lyft.com/gbfs/2.3/bkn/en")
    dagster: str = setting("DAGSTER", "http://127.0.0.1:3080")
    mlflow: str = setting("MLFLOW", "http://127.0.0.1:5065")
    # So much new live data makes a new training worth it: one week
    enough_hours: float = field(
        default_factory=lambda: float(os.environ.get("BF_ENOUGH_HOURS", 7 * 24))
    )

    @property
    def readings_folder(self) -> Path:
        return self.data / "live" / "readings"

    @property
    def models_folder(self) -> Path:
        return self.data / "models" / "live"

    @property
    def next_folder(self) -> Path:
        """New versions that run along, hidden, until somebody lets them go live."""
        return self.data / "models" / "next"

    @property
    def workshop(self) -> Path:
        """Where a training puts its table and its unfinished models."""
        return self.data / "studio" / "workshop"


READINGS, CLUES = "readings", "clues"  # the two Kafka topics
STEP = 12  # minutes between the readings a model looks at, the same as in the archive
HISTORY_DAYS = 7
FRESH = 5  # minutes: older readings only fill the history, nobody needs a prediction for them
MODELS = ("arrivals", "lightgbm")  # the first one answers in the app, the second one checks it
HIDDEN = "-next"  # added to the model's name in the predictions of a version that runs along
WAITS = (10, 30, 60)  # the waiting times we check afterwards
NEW_YORK = "America/New_York"
