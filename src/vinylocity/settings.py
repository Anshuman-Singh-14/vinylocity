"""The user's choices, in one readable file."""

import json
import os
from collections.abc import Callable
from pathlib import Path
from threading import RLock

from vinylocity import equaliser

DEFAULTS = {
    "theme": "art",          # "art" follows the album cover, "color" is always the same
    "color": "#8b6cff",
    "glass": True,
    "blur": 70,
    "clear": 26,             # how much of the desktop shows through
    "equaliser": equaliser.OFF,
    "eq_presets": [],        # the user's own: {"name", "gains"}
    "visual": "halo",        # behind the full view: see frontend/src/visuals.ts
    "visual_strength": 60,
    "pulse": True,           # the cover and the light behind it move with the bass
    "glow": True,            # the lyrics' glow follows the music
    "bar_visual": True,      # a soft spectrum in the player bar
    "mood": True,            # the colours change between quiet and loud parts
    "idle_show": 5,          # minutes without touching the PC before the fullscreen show, 0 is never
    "crossfade": 0,          # seconds, 0 is off
    "wave": True,            # the seek bar shows how loud the song gets
    "disc": True,            # show the spinning record
    "keep_copy": "ask",      # after favouriting a song on the external drive: ask, song, album, never
    "autoplay": False,       # carry on with similar songs when the queue ends
    "online_lyrics": False,  # sends the artist, title, album and length to lrclib.net
    "online_info": False,    # sends artist and album names to musicbrainz.org and listenbrainz.org
    "analyse": True,         # listen through songs in the background, to compare how they sound
    "adventure": 40,         # recommendations: 0 is familiar, 100 is adventurous
    "replaygain": "off",     # off, track or album: play everything about equally loud
    "pattern": "{album_artist}/{year} - {album}/{track} - {title}",  # for tidied folders
    "views": [],             # sorting and filters that the user saved: {"name", "page", "view"}
    "volume": 80,
    "shuffle": False,
    "repeat": "off",         # off, all or one
}
CHOICES = {
    "theme": ("art", "color"), "keep_copy": ("ask", "song", "album", "never"),
    "visual": ("off", "bars", "halo", "waves", "ridges", "stars", "grooves", "art"), "idle_show": (0, 1, 2, 5, 10, 20),
    "repeat": ("off", "all", "one"), "replaygain": ("off", "track", "album"),
}


def write_safely(path: Path, data) -> None:
    """A crash halfway leaves the old file as it was."""
    part = path.with_suffix(".part")
    part.write_text(json.dumps(data, indent=2), "utf8")
    os.replace(part, path)


def read_or(path: Path, default):
    try:
        return json.loads(path.read_text("utf8"))
    except (OSError, ValueError):
        return default


class Settings:
    defaults, choices = DEFAULTS, CHOICES

    def __init__(self, path: Path) -> None:
        self._path, self._lock = path, RLock()
        self.listeners: list[Callable[[dict], None]] = []
        saved = read_or(path, {})
        self._values = dict(self.defaults)
        for name, value in (saved if isinstance(saved, dict) else {}).items():
            if self._fits(name, value):
                self._values[name] = value

    def _fits(self, name: str, value) -> bool:
        if name in self.choices:
            return value in self.choices[name]
        if name == "pattern":
            return isinstance(value, str) and "{title}" in value and len(value) < 200
        if name in ("equaliser", "eq_presets"):
            return equaliser.fits(value) if name == "equaliser" else equaliser.presets_fit(value)
        if name == "crossfade":
            return type(value) in (int, float) and 0 <= value <= 12
        if name in ("volume", "blur", "clear", "visual_strength", "adventure"):
            return type(value) in (int, float) and 0 <= value <= 100
        return name in self.defaults and type(value) is type(self.defaults[name])

    def __getitem__(self, name: str):
        return self._values[name]

    @property
    def all(self) -> dict:
        return dict(self._values)

    def change(self, **values) -> dict:
        for name, value in values.items():
            if not self._fits(name, value):
                raise ValueError(f"{name} can't be {value!r}")
        with self._lock:
            self._values = self._values | values
            write_safely(self._path, self._values)
        for listener in self.listeners:
            listener(self.all)
        return self.all
