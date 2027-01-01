"""How we score a model: the same three numbers in training and on live predictions."""

import numpy as np


def riskiest(risk: np.ndarray, had_bike: np.ndarray, share: float = 0.01) -> np.ndarray:
    """Marks the riskiest 1% of the moments with a bike now. A tiny random number settles ties."""
    ties = np.random.default_rng(0).random(len(risk)) * 1e-9
    order = np.argsort(-np.where(had_bike, risk + ties, -1))
    warned = np.zeros(len(risk), bool)
    warned[order[: int(had_bike.sum() * share)]] = True
    return warned


def judge(risk: np.ndarray, empty_later: np.ndarray, had_bike: np.ndarray) -> dict[str, float]:
    """right: warnings that came true. found: stations that ran out and got a warning.
    honesty_error: how far the percentages are from what happened (Brier score x 1000)."""
    warned = riskiest(risk, had_bike)
    ran_out = empty_later & had_bike
    return {
        "right": 100 * float(empty_later[warned].mean()),
        "found": 100 * float((warned & empty_later).sum() / max(ran_out.sum(), 1)),
        "honesty_error": 1000 * float(np.mean((risk - empty_later) ** 2)),
        "says": 100 * float(risk.mean()),
        "happened": 100 * float(empty_later.mean()),
    }
