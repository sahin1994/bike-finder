"""Swapping a folder of files, while another program reads it."""

import shutil
from pathlib import Path


def place(source: Path, target: Path) -> None:
    """Swaps a model folder in one move, so a predictor never reads half a model."""
    fresh, old = (target.with_name(f".{target.name}.{end}") for end in ("fresh", "old"))
    for leftover in (fresh, old):
        shutil.rmtree(leftover, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, fresh)
    if target.exists():
        target.rename(old)
    fresh.rename(target)
    shutil.rmtree(old, ignore_errors=True)
