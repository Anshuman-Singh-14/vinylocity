import io
import time

import numpy as np
import pytest
import soundfile
from logloom import MemorySink, Loom
from mutagen.flac import FLAC, Picture
from PIL import Image

from vinylocity import drives
from vinylocity.db import Database
from vinylocity.library import Library
from vinylocity.scanner import Scanner


def picture(color) -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (300, 300), color).save(data, "JPEG")
    return data.getvalue()


def song(path, seconds=0.5, cover=None, **tags):
    path.parent.mkdir(parents=True, exist_ok=True)
    rate = 8000
    wave = np.sin(np.arange(int(rate * seconds)) * 2 * np.pi * 440 / rate) * 0.1
    soundfile.write(path, wave, rate)
    if path.suffix == ".flac":
        file = FLAC(path)
        for name, value in tags.items():
            file[name] = str(value)
        if cover:
            art = Picture()
            art.type, art.mime, art.data = 3, "image/jpeg", picture(cover)
            file.add_picture(art)
        file.save()
    return path


def album(root, artist="Nova", title="First Light", count=3, seconds=0.5, year=2001, cover="red", **tags):
    return [
        song(root / artist / title / f"{n:02}.flac", seconds, cover, title=f"{title} {n}", artist=artist,
             album=title, tracknumber=n, date=year, **tags)
        for n in range(1, count + 1)
    ]


def wait_for(check, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if result := check():
            return result
        time.sleep(0.02)
    raise AssertionError("It didn't happen in time")


@pytest.fixture
def loom():
    return Loom("test", "debug", [MemorySink()])


@pytest.fixture
def library(tmp_path):
    db = Database(tmp_path / "library.db")
    yield Library(db)
    db.close()


@pytest.fixture
def scanner(library, tmp_path, loom):
    return Scanner(library, tmp_path / "covers", loom.channel("library"), lambda kind: None)


@pytest.fixture
def music(tmp_path):
    folder = tmp_path / "music"
    folder.mkdir()
    return folder


@pytest.fixture
def hdd(tmp_path, monkeypatch):
    """A folder that passes for one on an external drive."""
    folder = tmp_path / "hdd"
    folder.mkdir()
    real = drives.is_external
    marked = {"on": False}
    monkeypatch.setattr(drives, "is_external", lambda root: marked["on"] or real(root))

    def add(library):
        marked["on"] = True
        try:
            return library.add_source(str(folder))
        finally:
            marked["on"] = False

    folder_add = type("Hdd", (), {"path": folder, "add": staticmethod(add)})
    return folder_add
