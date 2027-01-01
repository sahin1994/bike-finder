"""Our own network: predicts how fast bikes leave and arrive at every station.

It gives three scenarios (quiet, normal, busy), each with two speeds and a share. `chain.py` turns
those into the chance of every number of bikes, for any waiting time. Notebook 4 explains the idea.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn

from bike_finder.chain import REACH
from bike_finder.clues import HISTORY_CLUES

SCENARIOS = 3
FASTEST = 15.0  # at most this many bikes leave or arrive per half hour
UNKNOWN = 0  # the place in the list for a station the model has never seen


class SpeedNetwork(nn.Module):
    def __init__(self, stations: int, inputs: int, width: int = 256):
        super().__init__()
        self.character = nn.Embedding(stations + 1, 24)  # what it learns about each station
        self.think = nn.Sequential(
            nn.Linear(inputs + 24, width),
            nn.SiLU(),
            nn.Dropout(0.1),
            nn.Linear(width, width),
            nn.SiLU(),
            nn.Dropout(0.1),
            nn.Linear(width, width),
            nn.SiLU(),
            nn.Linear(width, 3 * SCENARIOS),
        )
        # Start with different scenarios, from quiet to busy
        self.start = nn.Parameter(torch.linspace(-1.5, 1.5 * (SCENARIOS - 2), SCENARIOS))

    def forward(self, facts, station):
        seen = torch.cat([facts, self.character(station)], dim=1)
        leave, arrive, share = self.think(seen).view(-1, 3, SCENARIOS).unbind(dim=1)
        shift = self.start - np.log(FASTEST)
        return (
            FASTEST * torch.sigmoid(leave + shift),
            FASTEST * torch.sigmoid(arrive + shift),
            torch.softmax(share, dim=1),
        )


def chances(bikes, room, leave, arrive):
    """The same math as in `chain.py`, in PyTorch, so the network can learn through it."""
    moves = torch.arange(-REACH, REACH + 1, device=leave.device)
    count = bikes[:, None] + moves
    can_leave = ((count > 0) & (moves > -REACH)).float()[:, None]
    can_arrive = ((count < room[:, None]) & (moves < REACH)).float()[:, None]
    events = (leave + arrive).clamp(min=1e-4)
    down = (leave / events)[..., None] * can_leave
    up = (arrive / events)[..., None] * can_arrive

    now = torch.zeros(*leave.shape, len(moves), device=leave.device)
    now[..., REACH] = 1
    log_weight, total = -events, 0
    most = events.max().item()
    for number in range(int(most + 4.5 * most**0.5 + 7)):
        total = total + torch.exp(log_weight)[..., None] * now
        log_weight = log_weight + torch.log(events) - np.log(number + 1)
        fell = nn.functional.pad((now * down)[..., 1:], (0, 1))
        rose = nn.functional.pad((now * up)[..., :-1], (1, 0))
        now = fell + rose + now * (1 - down - up)
    return total


class Preparer:
    """Turns clues into numbers a network likes: small and around zero."""

    def __init__(self, columns, counts, mean, spread):
        self.columns, self.counts = list(columns), list(counts)
        self.mean = np.asarray(mean, dtype="float32")
        self.spread = np.asarray(spread, dtype="float32")

    @classmethod
    def learn(cls, clues: pd.DataFrame) -> "Preparer":
        counts = [name for name in clues if clues[name].min() >= 0 and clues[name].max() > 24]
        self = cls(clues.columns, counts, 0, 1)
        table = self._widen(clues)
        self.mean, self.spread = (
            table.mean().to_numpy("float32"),
            table.std().clip(lower=1e-6).to_numpy("float32"),
        )
        return self

    def _widen(self, clues):
        table = clues[self.columns].astype("float32")
        table[self.counts] = np.log1p(table[self.counts].clip(lower=0))
        table["hour_sin"] = np.sin(clues["hour"] * np.pi / 12)
        table["hour_cos"] = np.cos(clues["hour"] * np.pi / 12)
        table["weekend"] = clues["weekday"] >= 5
        table["no_bike_now"] = clues["now"] == 0
        table["one_bike_now"] = clues["now"] == 1
        table["no_dock_now"] = clues["other"] == 0
        return table.astype("float32")

    def __call__(self, clues: pd.DataFrame) -> np.ndarray:
        """A blank clue becomes "average". Two extra columns say when the history is missing."""
        table = (self._widen(clues).to_numpy() - self.mean) / self.spread
        table = np.nan_to_num(table.clip(-6, 6), nan=0.0)
        no_day = clues["yesterday"].isna().to_numpy("float32")
        no_week = clues["week_ago"].isna().to_numpy("float32")
        return np.column_stack([table, no_day, no_week]).astype("float32")

    def by_hour(self, clues: pd.DataFrame) -> list[list[float]]:
        """The average of every clue for each hour of the day. Nights are quiet, and that is normal,
        so a night must be compared with other nights (see `clue_shift` in the predictor)."""
        hour = clues["hour"].astype(int).to_numpy()
        table = pd.DataFrame(self(clues)[:, : len(self.columns)])
        return table.groupby(hour).mean().reindex(range(24)).round(4).to_numpy().tolist()

    @property
    def history_columns(self) -> list[int]:
        return [self.columns.index(name) for name in HISTORY_CLUES]


class ArrivalsModel:
    name = "arrivals"

    def __init__(self, network, prepare, stations, about, device="cpu"):
        self.network = network.to(device).eval()
        self.prepare, self.stations, self.about, self.device = prepare, stations, about, device
        self.place = {station: number for number, station in enumerate(stations, start=1)}

    def places(self, station_ids) -> np.ndarray:
        return np.array([self.place.get(station, UNKNOWN) for station in station_ids])

    @torch.no_grad()
    def predict(self, clues: pd.DataFrame, station_ids) -> np.ndarray:
        """station x scenario x (bikes leaving per 30 min, arriving per 30 min, share)"""
        facts = torch.tensor(self.prepare(clues), device=self.device)
        place = torch.tensor(self.places(station_ids), device=self.device)
        return torch.stack(self.network(facts, place), dim=2).cpu().numpy()

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        torch.save(self.network.state_dict(), folder / "network.pt")
        notes = {
            **self.about,
            "stations": self.stations,
            "columns": self.prepare.columns,
            "counts": self.prepare.counts,
            "mean": self.prepare.mean.tolist(),
            "spread": self.prepare.spread.tolist(),
        }
        (folder / "about.json").write_text(json.dumps(notes))

    @classmethod
    def load(cls, folder: Path) -> "ArrivalsModel":
        notes = json.loads((folder / "about.json").read_text())
        prepare = Preparer(*(notes.pop(name) for name in ("columns", "counts", "mean", "spread")))
        stations = notes.pop("stations")
        network = SpeedNetwork(len(stations), len(prepare.mean) + 2)
        network.load_state_dict(
            torch.load(folder / "network.pt", map_location="cpu", weights_only=True)
        )
        return cls(network, prepare, stations, notes)
