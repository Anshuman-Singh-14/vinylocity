"""The equaliser: ten bands for taste, and a correction for your headphones underneath.

The headphone corrections come from AutoEq (github.com/jaakkopasanen/AutoEq, MIT licence), which
makes them from measurements by oratory1990, crinacle and others. The tone presets are our own.
"""

import json
import math
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from vinylocity.library import Refused, plain

BANDS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
WIDTH = 1.41  # the Q at which ten bands of one octave join smoothly
MOST = 12.0
KINDS = {"PK": "equalizer", "LSC": "lowshelf", "HSC": "highshelf"}
OFF = {"on": False, "preset": "Flat", "gains": [0.0] * 10, "headphone": None}
PRESETS = {  # gentle on purpose: a good recording needs little
    "Flat": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "Warm": [2, 2.5, 2.5, 1.5, 0.5, 0, -0.5, -1, -1.5, -1.5],
    "Bass lift": [5, 4.5, 3, 1, 0, 0, 0, 0, 0, 0],
    "Deep bass": [6, 4, 1, -0.5, -0.5, 0, 0, 0, 0, 0],
    "Less bass": [-6, -5, -3, -1, 0, 0, 0, 0, 0, 0],
    "Vocals": [-2, -1.5, -1, 0, 1, 2, 2.5, 1.5, 0, 0],
    "Clarity": [0, 0, -1, -1.5, -0.5, 0, 1, 2, 2, 1.5],
    "Air": [0, 0, 0, 0, 0, 0, 0.5, 1, 2.5, 4],
    "Soft treble": [0, 0, 0, 0, 0, 0, -0.5, -2, -3, -3.5],
    "Quiet listening": [6, 4.5, 2.5, 0.5, 0, 0, 0, 0.5, 2.5, 4],
    "Electronic": [4.5, 4, 1.5, -0.5, -1, 0, 0.5, 1.5, 2.5, 3],
    "Rock": [3, 2.5, 1.5, 0, -0.5, 0, 1, 2, 2, 1.5],
    "Acoustic": [1, 1.5, 1.5, 0.5, 0, 0.5, 1, 1.5, 1.5, 1],
    "Classical": [1, 1, 0.5, 0, 0, 0, 0, 0.5, 1, 1.5],
}


def _number(value, low: float, high: float) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def _gains(value) -> bool:
    return isinstance(value, list) and len(value) == len(BANDS) and all(_number(g, -MOST, MOST) for g in value)


def _headphone(value) -> bool:
    if value is None:
        return True
    return (isinstance(value, dict) and set(value) == {"name", "by", "filters"} and isinstance(value["name"], str) and len(value["name"]) < 200
            and isinstance(value["by"], str) and isinstance(value["filters"], list) and 0 < len(value["filters"]) <= 40
            and all(isinstance(f, dict) and set(f) == {"kind", "f", "gain", "q"} and f["kind"] in KINDS and _number(f["f"], 10, 22000)
                    and _number(f["gain"], -40, 40) and _number(f["q"], 0.05, 50) for f in value["filters"]))


def fits(value) -> bool:
    return (isinstance(value, dict) and set(value) == set(OFF) and isinstance(value["on"], bool) and isinstance(value["preset"], str)
            and _gains(value["gains"]) and _headphone(value["headphone"]))


def presets_fit(value) -> bool:
    return isinstance(value, list) and len(value) <= 200 and all(
        isinstance(p, dict) and set(p) == {"name", "gains"} and isinstance(p["name"], str) and 0 < len(p["name"]) <= 60 and _gains(p["gains"]) for p in value)


def filters(eq: dict) -> list[dict]:
    tone = [{"kind": "PK", "f": f, "gain": g, "q": WIDTH} for f, g in zip(BANDS, eq["gains"])]
    return (eq["headphone"]["filters"] if eq["headphone"] else []) + tone


def response(items: list[dict], hertz: float, rate: float = 48000) -> float:
    """How much the filters change one frequency, in dB. The usual formulas by Robert Bristow-Johnson."""
    total, w = 0.0, 2 * math.pi * hertz / rate
    for item in items:
        a, w0 = 10 ** (item["gain"] / 40), 2 * math.pi * min(item["f"], rate * 0.49) / rate
        cos, alpha = math.cos(w0), math.sin(w0) / (2 * item["q"])
        if item["kind"] == "PK":
            top, low = (1 + alpha * a, -2 * cos, 1 - alpha * a), (1 + alpha / a, -2 * cos, 1 - alpha / a)
        else:
            s, r = 1 if item["kind"] == "LSC" else -1, 2 * math.sqrt(a) * alpha
            top = (a * ((a + 1) - s * (a - 1) * cos + r), s * 2 * a * ((a - 1) - s * (a + 1) * cos), a * ((a + 1) - s * (a - 1) * cos - r))
            low = ((a + 1) + s * (a - 1) * cos + r, -s * 2 * ((a - 1) + s * (a + 1) * cos), (a + 1) + s * (a - 1) * cos - r)
        size = lambda c: abs(c[0] + c[1] * complex(math.cos(w), -math.sin(w)) + c[2] * complex(math.cos(2 * w), -math.sin(2 * w)))
        total += 20 * math.log10(size(top) / size(low))
    return total


def headroom(eq: dict) -> float:
    """Turn everything down by the highest boost, so that loud songs can't distort."""
    items = filters(eq)
    return -max(0.0, *(response(items, 20 * 1000 ** (i / 160)) for i in range(161)))


def chain(eq: dict) -> str:
    """For mpv. In 32-bit floats, so nothing is lost on the way. Empty when off: then nothing is touched."""
    if not eq["on"]:
        return ""
    parts = ["aformat=sample_fmts=fltp", f"volume@pre=volume={headroom(eq):.2f}dB:precision=float"]
    parts += [f"{KINDS[f['kind']]}@b{i}=f={f['f']:g}:t=q:w={f['q']:g}:g={f['gain']:.2f}" for i, f in enumerate(filters(eq))]
    return f"@eq:lavfi=[{','.join(parts)}]"


def commands(old: dict, new: dict) -> list[tuple] | None:
    """To go from one to the other while it plays. None if the filters themselves differ."""
    if not (old["on"] and new["on"]) or old["headphone"] != new["headphone"]:
        return None
    first = len(filters(new)) - len(BANDS)
    changed = [("eq", "gain", f"{b:.2f}", f"equalizer@b{first + i}") for i, (a, b) in enumerate(zip(old["gains"], new["gains"])) if a != b]
    return [("eq", "volume", f"{headroom(new):.2f}dB", "volume@pre"), *changed]


LINE = re.compile(r"Filter\s*\d*\s*:\s*ON\s+(PK|PEQ|LSC?|HSC?|LSQ|HSQ)\s+Fc\s+([\d.]+)\s*Hz\s+Gain\s+([-+]?[\d.]+)\s*dB(?:\s+Q\s+([\d.]+))?", re.I)


def read(text: str, name: str, by: str = "") -> dict:
    """The text format of AutoEq, Equalizer APO, Peace and squig.link."""
    kinds = {"PEQ": "PK", "LS": "LSC", "HS": "HSC", "LSQ": "LSC", "HSQ": "HSC"}
    found = [{"kind": kinds.get(k.upper(), k.upper()), "f": float(f), "gain": float(g), "q": float(q or 0.7)} for k, f, g, q in LINE.findall(text[:50_000])]
    headphone = {"name": name.strip()[:120] or "Imported", "by": by, "filters": found[:40]}
    if not found or not _headphone(headphone):
        raise Refused("That doesn't look like a parametric equaliser file. It needs lines like “Filter 1: ON PK Fc 105 Hz Gain 5.5 dB Q 0.70”.")
    return headphone


class Headphones:
    """Finds corrections in AutoEq's list on GitHub. The list is kept for a month."""

    SITE = "https://raw.githubusercontent.com/jaakkopasanen/AutoEq/master/results/"
    ENTRY = re.compile(r"^- \[(.+?)\]\(\./(.+)\) by (.+)$", re.M)

    def __init__(self, folder: Path, log) -> None:
        self._file, self._log = folder / "headphones.json", log
        self._list: list[dict] = []

    def _fetch(self, path: str) -> str:
        try:
            with urllib.request.urlopen(urllib.request.Request(self.SITE + path, headers={"User-Agent": "Vinylocity"}), timeout=20) as answer:
                return answer.read(5_000_000).decode("utf8")
        except OSError as error:
            self._log.warning("headphones.unreachable", exc=error)
            raise Refused("The list of headphones can't be reached now.") from None

    def _load(self) -> list[dict]:
        if self._list:
            return self._list
        fresh = self._file.exists() and time.time() - self._file.stat().st_mtime < 30 * 86400
        if not fresh:
            try:
                rows = [{"name": n, "path": p, "by": b} for n, p, b in self.ENTRY.findall(self._fetch("INDEX.md"))]
                if rows:
                    self._file.write_text(json.dumps(rows), "utf8")
            except Refused:
                if not self._file.exists():
                    raise
        self._list = json.loads(self._file.read_text("utf8"))
        return self._list

    def search(self, text: str) -> list[dict]:
        words = plain(text).split()
        if not words:
            return []
        trusted = {"oratory1990": 0, "crinacle": 1}  # the most respected measurements first
        found = [r for r in self._load() if all(w in plain(r["name"]) for w in words)]
        return sorted(found, key=lambda r: (len(r["name"]), r["name"], trusted.get(r["by"].split(" on ")[0], 2)))[:40]

    def get(self, path: str) -> dict:
        row = next((r for r in self._load() if r["path"] == path), None)  # only what is in the list
        if not row:
            raise Refused("Those headphones aren't in the list.")
        name = urllib.parse.unquote(path.rstrip("/").split("/")[-1])
        return read(self._fetch(f"{path}/{urllib.parse.quote(name)}%20ParametricEQ.txt"), row["name"], row["by"])
