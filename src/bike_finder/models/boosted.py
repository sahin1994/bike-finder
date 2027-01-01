"""LightGBM: one fixed question, "will there be no bike in about 30 minutes?".

It runs next to the network as a check. If it keeps winning, something is wrong with the network.
"""

import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd


class BoostedModel:
    name = "lightgbm"

    def __init__(self, trees: lgb.Booster, about: dict):
        self.trees, self.about = trees, about

    def predict(self, clues: pd.DataFrame, station_ids=None) -> np.ndarray:
        """The chance of no bike in 30 minutes, for every station."""
        table = clues[self.trees.feature_name()[:-1]].assign(minutes_ahead=np.float32(30))
        return self.trees.predict(table, num_threads=2)

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.trees.save_model(folder / "trees.txt")
        (folder / "about.json").write_text(json.dumps(self.about))

    @classmethod
    def load(cls, folder: Path) -> "BoostedModel":
        notes = json.loads((folder / "about.json").read_text())
        return cls(lgb.Booster(model_file=folder / "trees.txt"), notes)
