"""Downloads the monthly station and weather history, and checks that every file is complete.

    uv run bike-finder-download 2026-09 2026-10 2026-11

A file that is already here and complete is not downloaded again.
"""

import argparse
import base64
import hashlib
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

DATA = Path(__file__).parents[2] / "data" / "raw"
STORAGE = "https://storage.googleapis.com"

# What we call it: (the storage bucket, the folder in it)
SOURCES = {
    "stations": ("bike-sharing-history", "new-york-city/citibike"),
    "weather": ("weather-forecast-history", "new-york-city"),
}


class BadDownload(Exception):
    """The file that arrived is not the file that was published."""


def month(text: str) -> datetime:
    """Reads a month such as 2026-09."""
    try:
        return datetime.strptime(text, "%Y-%m")
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text} is not a month like 2026-09") from None


def remote_name(source: str, when: datetime) -> str:
    """The archive names its files like 2026/Sep.parquet."""
    return f"{SOURCES[source][1]}/{when.year}/{when:%b}.parquet"


def checksum(path: Path) -> str:
    """The file's MD5 checksum, written the way Google Cloud Storage writes it."""
    with path.open("rb") as file:
        return base64.b64encode(hashlib.file_digest(file, "md5").digest()).decode()


def download(source: str, when: datetime, folder: Path = DATA) -> tuple[Path, bool]:
    """Fetches one month. Returns where it is, and whether it had to be downloaded."""
    bucket, name = SOURCES[source][0], quote(remote_name(source, when), safe="")
    address = f"{STORAGE}/storage/v1/b/{bucket}/o/{name}"
    with urlopen(address, timeout=30) as answer:
        published = json.load(answer)["md5Hash"]

    path = folder / source / f"{when:%Y-%m}.parquet"
    if path.exists() and checksum(path) == published:
        return path, False

    # Write next to the real file first, so a broken download never looks finished
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_suffix(".part")
    with urlopen(f"{address}?alt=media", timeout=60) as answer, unfinished.open("wb") as file:
        while piece := answer.read(1 << 20):
            file.write(piece)
    if checksum(unfinished) != published:
        unfinished.unlink()
        raise BadDownload(f"{source} {when:%Y-%m} did not arrive complete. Please try again.")
    unfinished.replace(path)
    return path, True


def main() -> None:
    parser = argparse.ArgumentParser(description="Download station and weather history.")
    parser.add_argument("months", nargs="+", type=month, help="for example 2026-09 2026-10")
    for when in parser.parse_args().months:
        for source in SOURCES:
            path, is_new = download(source, when)
            size = path.stat().st_size / 1e6
            print(f"{source:9}{when:%Y-%m}  {size:6.1f} MB  {'new' if is_new else 'already here'}")


if __name__ == "__main__":
    main()
