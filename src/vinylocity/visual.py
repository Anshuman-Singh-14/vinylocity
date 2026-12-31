"""What a song looks like: how loud each part of its sound is, 50 times a second.

It is worked out from the file ahead of time and drawn at the position that is playing. So the
picture can't lag behind the sound, and playback itself is left alone.
"""

import os
import struct
import tempfile
from collections import OrderedDict
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from threading import RLock

import numpy as np

FPS, BANDS = 50, 64
LOW, HIGH = 32, 16000
RANGE = 52  # dB between dark and full
EXTRA = 3   # after the bands: loudness, bass, and beats


def _blocks(path: str):
    """The song in mono, a second at a time, and its rate."""
    import soundfile

    with soundfile.SoundFile(path) as file:
        fold = max(1, round(file.samplerate / 48000))  # nothing above 16 kHz is drawn, so 96 kHz only costs time
        yield file.samplerate / fold
        while len(block := file.read(file.samplerate, "float32", always_2d=True)):
            mono = block @ np.full(block.shape[1], 1 / block.shape[1], "float32")  # a second at a time stays in the processor's own memory
            yield mono[: len(mono) // fold * fold].reshape(-1, fold) @ np.full(fold, 1 / fold, "float32") if fold > 1 else mono


def _ahead(blocks):
    """Read the next piece while this one is worked on."""
    with ThreadPoolExecutor(1) as reader:
        coming = reader.submit(next, blocks, None)
        while (block := coming.result()) is not None:
            coming = reader.submit(next, blocks, None)
            yield block


def _decode(path: str, folder: str) -> str:
    """Formats that soundfile doesn't know, through mpv."""
    from vinylocity import engine

    out = os.path.join(folder, "song.wav")
    player = engine.load().MPV(ao="pcm", ao_pcm_file=out, vid="no", osc="no", load_scripts="no", ytdl="no", audio_samplerate=44100, audio_channels="mono")
    try:
        player.play(path)
        player.wait_for_playback(timeout=60)
    finally:
        player.terminate()
    return out


def analyse(path: str) -> bytes:
    from vinylocity.sound import CAN_READ

    if Path(path).suffix.lower() in CAN_READ:
        return _analyse(path)
    with tempfile.TemporaryDirectory() as folder:
        return _analyse(_decode(path, folder))


def _analyse(path: str) -> bytes:
    blocks = _blocks(path)
    rate = next(blocks)
    hop = rate / FPS
    # A long window tells low notes apart, a short one keeps drums sharp.
    long, short = 2 ** round(np.log2(rate * 0.09)), 2 ** round(np.log2(rate * 0.023))
    edges = np.geomspace(LOW, min(HIGH, rate * 0.46), BANDS + 1)

    def first(size: int) -> np.ndarray:
        """Where each band starts among the frequencies. A band narrower than one gets the nearest."""
        return np.minimum(np.round(edges * size / rate).astype(int), size // 2)

    places_of = {size: first(size) for size in (long, short)}
    sizes = {size: np.maximum(1, np.diff(at)).astype("float32") for size, at in places_of.items()}
    windows = {size: np.hanning(size).astype("float32") / size for size in (long, short)}
    middle = np.sqrt(edges[1:] * edges[:-1])
    blend = np.clip(np.log2(middle / 300), 0, 1).astype("float32")  # from the long to the short window, around 300-600 Hz
    rows, kept, start, count = [], np.zeros(long // 2, "float32"), -(long // 2), 0

    def powers(sound: np.ndarray, places: np.ndarray, size: int) -> np.ndarray:
        starts = np.clip(places - size // 2, 0, max(0, len(sound) - size))
        waves = np.fft.rfft(np.lib.stride_tricks.sliding_window_view(sound, size)[starts] * windows[size], axis=1)
        return np.add.reduceat(waves.real ** 2 + waves.imag ** 2, places_of[size], axis=1)[:, :-1] / sizes[size]

    def measure(sound: np.ndarray, first: int, last: bool) -> None:
        nonlocal count
        middles = []
        while (at := round(count * hop)) + long // 2 <= first + len(sound) or (last and at < first + len(sound) - long // 2):
            middles.append(at - first)
            count += 1
        for i in range(0, len(middles), 64):
            places = np.array(middles[i : i + 64])
            # Low notes change slowly, so every second moment is enough for the long window.
            some = powers(sound, places[::2], long)
            slow = np.repeat(some, 2, axis=0)[: len(places)]
            slow[1:-1:2] = (some[:-1] + some[1:])[: len(slow[1:-1:2])] / 2
            total = slow * (1 - blend) + powers(sound, places, short) * blend
            rows.append(total)

    for block in _ahead(blocks):
        sound = np.concatenate([kept, block])
        measure(sound, start, False)
        keep = min(len(sound), long + int(hop) + 1)
        start += len(sound) - keep
        kept = sound[-keep:]
    measure(np.concatenate([kept, np.zeros(long, "float32")])[: max(long, len(kept) + long // 2)], start, True)
    power = np.concatenate(rows) if rows else np.zeros((1, BANDS), "float32")

    level = 10 * np.log10(power + 1e-12) + 2.6 * np.log2(middle / 1000)  # music gets weaker towards the top; make up for it
    top = np.percentile(level, 99.6)
    bands = np.clip((level - top + RANGE) / RANGE, 0, 1)
    if top < -95:
        bands[:] = 0  # silence
    loud = np.sqrt((bands ** 2).mean(axis=1))
    bass = bands[:, middle < 140].mean(axis=1)
    out = np.concatenate([bands, _scale(loud)[:, None], _scale(bass)[:, None], _beats(bands, middle)[:, None]], axis=1)
    return struct.pack("<4sHHI", b"SND1", FPS, BANDS + EXTRA, len(out)) + np.round(out * 255).astype("uint8").tobytes()


def _scale(values: np.ndarray) -> np.ndarray:
    low, high = np.percentile(values, 5), np.percentile(values, 99)
    return np.clip((values - low) / max(0.05, high - low), 0, 1)


def _beats(bands: np.ndarray, middle: np.ndarray) -> np.ndarray:
    """1 where a strong hit starts, less for weak ones, otherwise 0."""
    low = bands[:, middle < 160].mean(axis=1) * 1.5 + bands[:, middle > 1500].mean(axis=1)
    rise = np.maximum(0, np.diff(low, prepend=low[:1], n=1))
    rise[1:] += np.maximum(0, rise[:-1]) * 0.5
    around = np.convolve(rise, np.ones(FPS) / FPS, "same")
    over, out = rise - 1.6 * around - 0.02, np.zeros(len(rise))
    last = -FPS
    for i in np.flatnonzero(over > 0):
        if over[i] >= over[max(0, i - 3) : i + 4].max() and i - last >= FPS // 5:
            out[i], last = over[i], i
    return np.clip(out / max(1e-6, np.percentile(out[out > 0], 90)), 0, 1) if out.any() else out


def _calm() -> None:
    import psutil

    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    os.environ["OMP_NUM_THREADS"] = "1"


class Visuals:
    """Works out one song at a time in another process, and remembers the last few."""

    def __init__(self, library, player, log, keep: int = 8) -> None:
        self._library, self._player, self._log, self._most = library, player, log, keep
        self._lock, self._pool = RLock(), None
        self._found: OrderedDict[tuple, Future] = OrderedDict()

    def _ask(self, track: int) -> Future | None:
        files = self._library.files(track)
        if not files:
            return None
        key = (str(files[0]), files[0].stat().st_mtime)
        with self._lock:
            if key not in self._found:
                self._pool = self._pool or ProcessPoolExecutor(1, initializer=_calm)
                self._found[key] = self._pool.submit(analyse, key[0])
                while len(self._found) > self._most:
                    self._found.popitem(last=False)[1].cancel()
            self._found.move_to_end(key)
            return self._found[key]

    def get(self, track: int) -> bytes | None:
        try:
            if (asked := self._ask(track)) is None:
                return None
            data = asked.result(timeout=90)
            following = self._player.queue[self._player.index + 1 : self._player.index + 2]
            if following and self._player.current == track:
                self._ask(following[0])  # ready before it starts
            return data
        except Exception as error:
            self._log.warning("visual.failed", track=track, exc=error)
            return None

    def stop(self) -> None:
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
