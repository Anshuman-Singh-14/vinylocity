"""Finds and loads mpv, which does the decoding and playing."""

import ctypes
import os
import sys
from pathlib import Path

DLL = "libmpv-2.dll"


class NoEngine(Exception):
    pass


def folders() -> list[Path]:
    inside = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    places = [Path(os.environ["VINYLOCITY_MPV"])] if os.environ.get("VINYLOCITY_MPV") else []
    # Stremio brings the same library, which is handy until this app has its own copy.
    stremio = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Stremio"
    return [*places, inside / "engine", inside, stremio]


def load():
    """The mpv module. python-mpv looks for the DLL on PATH, once, when it is imported."""
    folder = next((folder for folder in folders() if (folder / DLL).is_file()), None)
    if folder is None:
        raise NoEngine(f"The audio engine ({DLL}) is missing.")
    # Windows unloads its media controls when the last player closes, sometimes while one of their threads
    # still runs, and then everything crashes. This keeps them loaded.
    ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(ctypes.c_void_p()))
    before = os.environ["PATH"]
    os.environ["PATH"] = f"{folder}{os.pathsep}{before}"
    try:
        import mpv
    finally:
        os.environ["PATH"] = before
    return mpv
