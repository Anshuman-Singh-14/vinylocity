"""Listens to songs: is a lossless file really lossless, and which songs sound alike?"""

import os
import time
from pathlib import Path
from threading import Event, Thread

import numpy as np

LENGTH, PARTS = 10, (0.2, 0.5, 0.75)  # seconds, and where in the song
SIZE, HOP = 4096, 1024
CAN_READ = {".flac", ".wav", ".aif", ".aiff", ".ogg", ".oga", ".opus", ".mp3"}
CLIFF = 16  # dB lost within a few hundred Hz. Music fades out; only a filter cuts


def _spectrum(path: str) -> tuple[np.ndarray, int]:
    """Power for each moment (rows) and frequency (columns), from three parts of a song."""
    import soundfile

    with soundfile.SoundFile(path) as file:
        rate, want = file.samplerate, LENGTH * file.samplerate
        places = [int(part * file.frames) for part in PARTS] if file.frames > 4 * want else [0]
        pieces = []
        for place in places:
            file.seek(place)
            pieces.append(file.read(want if len(places) > 1 else 3 * want, "float32", always_2d=True).mean(axis=1))
    window, rows = np.hanning(SIZE).astype("float32"), []
    for piece in pieces:
        if len(piece) >= SIZE:
            frames = np.lib.stride_tricks.sliding_window_view(piece, SIZE)[::HOP]
            rows.append(np.abs(np.fft.rfft(frames * window, axis=1)).astype("float32") ** 2)
    if not rows:
        raise ValueError("too short")
    return np.concatenate(rows), rate


def find_cutoff(power: np.ndarray, rate: int) -> float | None:
    """Where the sound stops as if cut off, in Hz. None if it doesn't."""
    step = rate / SIZE
    loud = power[power.sum(axis=1) > np.percentile(power.sum(axis=1), 40)]
    level = 10 * np.log10(np.percentile(loud, 90, axis=0) + 1e-12)
    width = max(1, round(150 / step))
    level = np.convolve(level, np.ones(width) / width, "same")
    at = lambda hertz: min(len(level) - 1, round(hertz / step))
    top = rate / 2
    best = (0.0, None)
    for hertz in range(11000, int(min(top - 700, 40000)), 100):
        below, above = level[at(hertz - 500) : at(hertz - 100)].mean(), level[at(hertz + 250) : at(hertz + 650)].mean()
        rest = level[at(hertz + 250) : at(top - 150)]
        if below - above > best[0] and rest.max() < below - CLIFF * 0.7:
            best = (below - above, hertz)
    return best[1] if best[0] >= CLIFF else None


def judge(power: np.ndarray, rate: int) -> tuple[str, float | None]:
    if rate < 44100:
        return "unknown", None
    cutoff = find_cutoff(power, rate)
    if cutoff is None:
        return "fine", None
    if rate >= 88200 and cutoff >= 20600:
        # Nothing above what a CD holds: probably a CD, saved with bigger numbers.
        return ("upsampled", cutoff) if cutoff <= 24500 else ("fine", None)
    # Above 20.5 kHz a cut is normal: it is how CDs are made.
    return ("suspicious", cutoff) if cutoff <= 20500 else ("fine", None)


def describe(power: np.ndarray, rate: int) -> tuple[np.ndarray, float, float]:
    """Numbers that are close for songs that sound alike, the tempo, and how energetic it is."""
    hertz = np.arange(power.shape[1]) * rate / SIZE
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    edges = np.interp(np.linspace(mel(40), mel(min(16000, rate / 2)), 34), mel(hertz), np.arange(len(hertz)))
    bands = np.stack([power[:, int(a) : max(int(a) + 1, int(b))].mean(axis=1) for a, b in zip(edges, edges[2:])], 1)
    logs = np.log(bands + 1e-9)
    n = logs.shape[1]
    turn = np.cos(np.pi / n * (np.arange(n) + 0.5)[None] * np.arange(14)[:, None])
    shape = logs @ turn.T / n  # the tone colour, as speech recognition describes it
    total = power.sum(axis=1) + 1e-9
    bright = np.log((power @ hertz) / total + 1)
    flat = np.log(bands + 1e-9).mean(axis=1) - np.log(bands.mean(axis=1) + 1e-9)
    rise = np.maximum(0, np.diff(logs, axis=0)).mean(axis=1)
    rise = rise - rise.mean()
    beat = np.correlate(rise, rise, "full")[len(rise) - 1 :]
    per_minute = 60 * rate / HOP
    lags = np.arange(max(1, int(per_minute / 190)), min(len(beat) - 1, int(per_minute / 55)))
    tempo, pulse = 0.0, 0.0
    if len(lags) and beat[0] > 0:
        # People feel most music near 115 beats a minute, so prefer that over half or double.
        likely = np.exp(-0.5 * (np.log2(per_minute / lags / 115) / 0.9) ** 2)
        lag = lags[np.argmax(beat[lags] * likely)]
        tempo, pulse = float(per_minute / lag), float(beat[lag] / beat[0])
    loud = np.log(total)
    energy = float(np.clip((np.median(loud) + 2) / 14, 0, 1) * 0.6 + np.clip(rise.std() * 2, 0, 1) * 0.4)
    vector = np.concatenate([shape.mean(0), shape.std(0), [bright.mean(), bright.std(), flat.mean(), loud.std(),
                             np.log2(max(tempo, 40) / 100), pulse, energy, rise.std()]])
    return vector.astype("float32"), tempo, energy


def listen(path: str) -> dict:
    power, rate = _spectrum(path)
    vector, tempo, energy = describe(power, rate)
    verdict, cutoff = judge(power, rate) if Path(path).suffix.lower() in (".flac", ".wav", ".aif", ".aiff") else (None, None)
    return {"vector": vector.tobytes(), "tempo": tempo, "energy": energy, "verdict": verdict, "cutoff": cutoff}


def quietly() -> None:
    """For the other process: only use what nobody else needs."""
    import psutil

    psutil.Process().nice(psutil.IDLE_PRIORITY_CLASS)
    os.environ["OMP_NUM_THREADS"] = "1"


class Listener:
    """Goes through the library in the background, one song at a time."""

    def __init__(self, library, settings, log, changed) -> None:
        self._library, self._settings, self._log, self._changed = library, settings, log, changed
        self._stop, self._wake = Event(), Event()
        self._given_up: set[int] = set()  # files that can't be read, until the next start
        self.now = False  # the user asked for it, so don't wait for the charger
        self.progress: dict | None = None

    def start(self) -> None:
        Thread(target=self._work, name="listener", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self, now: bool = False) -> None:
        self.now = self.now or now
        self._wake.set()

    def waiting(self) -> list[dict]:
        roots = self._library.roots()
        rows = self._library.db.all(
            "SELECT f.id, f.source_id, f.path, f.track_id, f.lossless FROM files f LEFT JOIN sounds s ON"
            " s.track_id = f.track_id WHERE s.track_id IS NULL OR (f.lossless AND f.verdict IS NULL) ORDER BY f.id DESC")
        return [r for r in rows if r["source_id"] in roots and r["id"] not in self._given_up
                and Path(r["path"]).suffix.lower() in CAN_READ]

    def _may_work(self) -> bool:
        import psutil

        battery = psutil.sensors_battery()
        return self.now or self._settings["analyse"] and (battery is None or battery.power_plugged)

    def _work(self) -> None:
        from concurrent.futures import ProcessPoolExecutor

        self._stop.wait(8)  # let the app open first
        while not self._stop.is_set():
            self._wake.clear()
            rows = self.waiting() if self._may_work() else []
            if rows:
                try:
                    with ProcessPoolExecutor(1, initializer=quietly) as pool, self._log.span("listen", "info") as result:
                        result.update(self._go(pool, rows))
                except Exception as error:
                    self._log.error("listen.failed", exc=error)
                self.progress = None
                self._changed("listening")
                self._changed("library")
            self.now = False
            self._wake.wait(300)

    def _go(self, pool, rows: list[dict]) -> dict:
        done, broken, suspicious, shown = 0, 0, 0, 0.0
        for row in rows:
            if self._stop.is_set() or not self._may_work():
                break
            root = self._library.roots().get(row["source_id"])
            if root is None:
                continue
            try:
                found = pool.submit(listen, str(root / row["path"])).result(timeout=60)
                self.save(row, found)
                suspicious += found["verdict"] in ("suspicious", "upsampled")
            except Exception as error:
                broken += 1
                self._given_up.add(row["id"])
                self._log.debug("listen.unreadable", file=row["path"], exc=error)
            done += 1
            if time.monotonic() - shown > 1:
                shown = time.monotonic()
                self.progress = {"done": done, "total": len(rows)}
                self._changed("listening")
        return {"songs": done, "broken": broken, "suspicious": suspicious}

    def save(self, row: dict, found: dict) -> None:
        with self._library.db.transaction():
            self._library.db.run("INSERT OR REPLACE INTO sounds VALUES (?, ?, ?, ?)", row["track_id"], found["vector"], found["tempo"], found["energy"])
            if found["verdict"]:
                self._library.db.run("UPDATE files SET verdict = ?, cutoff = ? WHERE id = ?", found["verdict"], found["cutoff"], row["id"])
