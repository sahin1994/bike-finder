"""The download is tested without the internet: a small stand-in plays the storage."""

import base64
import hashlib
import io
import json
from datetime import datetime

import pytest

from bike_finder import download as d

SEPTEMBER = datetime(2026, 9, 1)


@pytest.fixture
def storage(monkeypatch):
    """Serves `content`, and counts how often the file itself is fetched."""

    class Storage:
        content = b"bikes"
        published = b"bikes"
        fetched = 0

        def open(self, address, timeout):
            if address.endswith("?alt=media"):
                self.fetched += 1
                return io.BytesIO(self.content)
            md5 = base64.b64encode(hashlib.md5(self.published).digest()).decode()
            return io.BytesIO(json.dumps({"md5Hash": md5}).encode())

    storage = Storage()
    monkeypatch.setattr(d, "urlopen", storage.open)
    return storage


def test_file_names_follow_the_archive():
    assert d.remote_name("stations", SEPTEMBER) == "new-york-city/citibike/2026/Sep.parquet"
    assert d.remote_name("weather", SEPTEMBER) == "new-york-city/2026/Sep.parquet"


def test_a_complete_file_is_not_downloaded_twice(storage, tmp_path):
    path, is_new = d.download("stations", SEPTEMBER, tmp_path)
    assert is_new
    assert path.read_bytes() == b"bikes"
    assert d.download("stations", SEPTEMBER, tmp_path) == (path, False)
    assert storage.fetched == 1


def test_a_damaged_file_is_replaced(storage, tmp_path):
    path, _ = d.download("stations", SEPTEMBER, tmp_path)
    path.write_bytes(b"bik")
    assert d.download("stations", SEPTEMBER, tmp_path) == (path, True)
    assert path.read_bytes() == b"bikes"


def test_a_broken_download_leaves_nothing_behind(storage, tmp_path):
    storage.content = b"bik"
    with pytest.raises(d.BadDownload):
        d.download("stations", SEPTEMBER, tmp_path)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
