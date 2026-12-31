"""Playback and the queue.

mpv holds at most two songs: this one and the next, which it opens early so there is no gap.
For a crossfade a second mpv starts the next song, and the two swap places.
Everything else about the queue is decided here.
"""

import math
import random
import time
from collections.abc import Callable
from pathlib import Path
from queue import Queue
from threading import Event, RLock, Thread, Timer

from vinylocity import engine, equaliser
from vinylocity.library import Library
from vinylocity.settings import Settings, read_or, write_safely

PREVIOUS_RESTARTS = 3.0  # after this many seconds, Previous goes to the start of the song
SLEEPY = 30.0  # seconds to fade out before the sleep timer ends
LEVELS = {"fatal": "critical", "error": "error", "warn": "warning"}


class Player:
    def __init__(self, library: Library, settings: Settings, memory: Path, log,
                 changed: Callable[[], None], audio: str | None = None) -> None:
        self._library, self._settings, self._memory = library, settings, memory
        self._log, self._changed = log, changed
        self._lock = RLock()
        self._events: Queue = Queue()
        self.queue: list[int] = []   # in playing order
        self._plain: list[int] = []  # the order before shuffling
        self.index = -1
        self._origin = ""
        self._entry = self._next_entry = None  # mpv's numbers for its two songs
        self._next_index: int | None = None
        self._play: int | None = None          # the row in the play history
        self._heard, self._since = 0.0, None   # seconds listened, and when that last started
        self._asked_at: float | None = None    # to measure the time from click to sound
        self._closed = False
        self._eq = settings["equaliser"]
        self._settle: Timer | None = None
        self.similar: Callable[[int, set[int]], list[int]] = lambda track, skip: []  # see recommend.py

        self._audio = audio
        self._fade: tuple[float, float] | None = None  # when the crossfade began, and how long it takes
        self._ready: tuple | None = None               # what the second mpv has waiting
        self._sleep: float | str | None = None         # when to stop, or "song" for the end of this one
        self._quieter = 1.0                            # by the sleep timer
        self._tick = Event()
        self._mpv = self._make(controls=True)
        self._spare = None
        Thread(target=self._follow, name="player", daemon=True).start()
        Thread(target=self._keep_time, name="fades", daemon=True).start()
        self._remember_last_time()

        settings.listeners.append(self._settings_changed)
        settings.listeners.append(self._equalise)

    def _make(self, controls: bool):
        mpv, log = engine.load(), self._log
        player = mpv.MPV(
            vid="no", audio_display="no", gapless_audio="weak", prefetch_playlist="yes", idle="yes",
            cache="yes", demuxer_max_bytes="64MiB", audio_client_name="Vinylocity",
            # Its scripts draw controls over videos. Without them it starts faster, too.
            load_scripts="no", osc="no", ytdl="no", load_stats_overlay="no", load_console="no",
            load_auto_profiles="no", load_select="no", load_positioning="no", load_commands="no",
            media_controls="yes" if controls else "no", replaygain=self._gain(self._settings),
            af=equaliser.chain(self._eq), volume=self._settings["volume"], loglevel="warn",
            log_handler=lambda level, part, text: log.log(
                LEVELS.get(level, "debug"), "mpv", text.strip(), part=part
            ),
            **({"ao": self._audio} if self._audio else {}),
        )

        # Only pass events on: calling mpv from inside its own events could lock up.
        @player.event_callback("start-file", "end-file", "playback-restart")
        def on_event(event) -> None:
            facts = event.as_dict(decoder=lambda raw: raw.decode("utf8", "replace"))
            self._events.put((facts["event"], facts | {"source": player}))

        keys = {"PLAYPAUSE": self.toggle, "PLAY": lambda: self.pause(False), "PAUSE": lambda: self.pause(True),
                "PAUSEONLY": lambda: self.pause(True), "PLAYONLY": lambda: self.pause(False),
                "STOP": lambda: self.pause(True), "NEXT": self.next, "PREV": self.previous}
        for key, action in keys.items():
            player.register_key_binding(
                key, lambda state, *_, act=action: self._events.put(("key", act)) if state[0] in "dp" else None
            )
        return player

    def _both(self) -> list:
        return [player for player in (self._mpv, self._spare) if player is not None]

    def _settings_changed(self, values: dict) -> None:
        for player in self._both():
            player.replaygain = self._gain(values)
        self._tick.set()

    @staticmethod
    def _gain(values) -> str:
        return {"off": "no"}.get(values["replaygain"], values["replaygain"])

    def _equalise(self, values: dict) -> None:
        """Change the sound while it plays. mpv forgets these quick changes at the next seek, so set
        them for good once the user stops moving a slider."""
        old, new = self._eq, values["equaliser"]
        if new == old or self._closed:
            return
        self._eq = new
        if self._settle:
            self._settle.cancel()
        steps = equaliser.commands(old, new)
        if steps is None:
            return self._set_filters()
        try:
            for step in steps:
                self._mpv.command("af-command", *step)
        except Exception:  # nothing is loaded
            pass
        self._settle = Timer(0.5, self._set_filters)
        self._settle.daemon = True
        self._settle.start()

    def _set_filters(self) -> None:
        if not self._closed:
            try:
                for player in self._both():
                    player["af"] = equaliser.chain(self._eq)
            except Exception as error:
                self._log.error("equaliser.failed", exc=error)

    # What the page shows

    def state(self) -> dict:
        with self._lock:
            track = self.current
            rows = self._library.tracks(ids=[track]) if track else []
            return {
                "track": rows[0] | {"colors": self._library.colors(rows[0]["cover"])} if rows else None,
                "index": self.index,
                "length": len(self.queue),
                "paused": self.paused,
                "position": self._position(),
                "volume": self._settings["volume"],
                "shuffle": self._settings["shuffle"],
                "repeat": self._settings["repeat"],
                "sleep": self._sleep if self._sleep in (None, "song") else max(0, round(self._sleep - time.monotonic())),
            }

    @property
    def current(self) -> int | None:
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    @property
    def paused(self) -> bool:
        """Also after the last song: nothing plays then, though mpv isn't paused."""
        return self._entry is None or bool(self._mpv.pause)

    def _position(self) -> float:
        try:
            return float(self._mpv.time_pos or 0)
        except Exception:  # nothing is loaded at this moment
            return 0.0

    # Commands

    def play(self, tracks: list[int], start: int = 0, origin: str = "", shuffle: bool | None = None) -> None:
        if not tracks:
            return
        with self._lock:
            if shuffle is not None:
                self._settings.change(shuffle=shuffle)
                if shuffle:
                    start = random.randrange(len(tracks))
            self._asked_at = time.perf_counter()
            self._end("skipped")
            self._plain, self._origin = list(tracks), origin
            start = max(0, min(start, len(tracks) - 1))
            self.queue, self.index = list(tracks), start
            if self._settings["shuffle"]:
                rest = tracks[:start] + tracks[start + 1:]
                random.shuffle(rest)
                self.queue, self.index = [tracks[start], *rest], 0
            self._open(self.index)
        self._changed()

    def jump(self, index: int) -> None:
        with self._lock:
            if 0 <= index < len(self.queue):
                self._asked_at = time.perf_counter()
                self._end("skipped")
                self._open(index)
        self._changed()

    def toggle(self) -> None:
        self.pause(not self.paused)

    def pause(self, on: bool) -> None:
        with self._lock:
            if self._entry is None and self.current is not None and not on:
                self._open(self.index)  # the queue had ended
            else:
                self._finish_fade()
                self._mpv.pause = on
                self._count(running=not on and self._play is not None)
                if not on and self._play is None and self._entry is not None:
                    self._begin()  # a song from last time, that was waiting
        self._remember()
        self._changed()

    def next(self) -> None:
        with self._lock:
            following = self._after(self.index, by_user=True)
            if following is None:
                return
            self._asked_at = time.perf_counter()
            self._end("skipped")
            self._open(following)
        self._changed()

    def previous(self) -> None:
        with self._lock:
            if self._position() > PREVIOUS_RESTARTS or self.index <= 0:
                self.seek(0)
                return
            self._end("skipped")
            self._open(self.index - 1)
        self._changed()

    def seek(self, seconds: float) -> None:
        with self._lock:
            if self._entry is not None:
                self._finish_fade()
                self._mpv.command("seek", max(0.0, seconds), "absolute+exact")
        self._changed()

    def volume(self, value: float) -> None:
        self._settings.change(volume=max(0, min(100, value)))
        for player in self._both():
            player.volume = self._settings["volume"]
        self._changed()

    def shuffle(self, on: bool) -> None:
        with self._lock:
            self._settings.change(shuffle=on)
            if (track := self.current) is not None:
                if on:
                    rest = self.queue[: self.index] + self.queue[self.index + 1 :]
                    random.shuffle(rest)
                    self.queue, self.index = [track, *rest], 0
                else:
                    self.queue = list(self._plain)
                    self.index = self.queue.index(track)
                self._line_up()
        self._remember()
        self._changed()

    def repeat(self, mode: str) -> None:
        with self._lock:
            self._settings.change(repeat=mode)
            self._line_up()
        self._changed()

    def add(self, tracks: list[int], now: bool = False) -> None:
        """Add to the end of the queue, or right after this song."""
        with self._lock:
            if self.current is None:
                return self.play(tracks)
            at = self.index + 1 if now else len(self.queue)
            self.queue[at:at] = tracks
            plain = self._plain.index(self.current) + 1 if now else len(self._plain)
            self._plain[plain:plain] = tracks
            self._line_up()
        self._remember()
        self._changed()

    def remove(self, index: int) -> None:
        with self._lock:
            if index == self.index or not 0 <= index < len(self.queue):
                return
            self._plain.remove(self.queue.pop(index))
            self.index -= index < self.index
            self._line_up()
        self._remember()
        self._changed()

    def refresh(self) -> None:
        """The sources changed, so the next song may be elsewhere now."""
        with self._lock:
            if self._entry is not None:
                self._line_up()
        self._changed()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._remember()
            self._end("stopped")
            self._closed = True
            if self._settle:
                self._settle.cancel()
        self._events.put(("quit", {}))
        self._tick.set()
        for player in self._both():
            player.terminate()

    def sleep(self, minutes: float) -> None:
        """Stop after so many minutes, softly. 0 turns it off, less than 0 means at the end of this song."""
        if not math.isfinite(minutes) or minutes > 24 * 60:
            raise ValueError("The sleep timer can be at most a day")
        with self._lock:
            self._sleep = None if not minutes else "song" if minutes < 0 else time.monotonic() + minutes * 60
            self._quieter = 1.0
            self._set_gains()
            self._line_up()
        self._log.info("sleep.set", minutes=minutes)
        self._tick.set()
        self._changed()

    # Fades: from one song to the next, and before sleeping

    def _keep_time(self) -> None:
        while not self._closed:
            timed = self._settings["crossfade"] or self._sleep not in (None, "song")
            self._tick.wait(0.02 if self._fade else 0.2 if timed else None)
            self._tick.clear()
            try:
                with self._lock:
                    if self._closed:
                        return
                    news = self._step()
                if news:
                    self._changed()
            except Exception as error:
                self._log.error("fade.failed", exc=error)
                time.sleep(1)

    def _step(self) -> bool:
        now, news = time.monotonic(), False
        if self._sleep not in (None, "song"):
            left = self._sleep - now
            if left <= 0:
                self._sleep = None
                self._log.info("sleep.now")
                self.pause(True)
                self._quieter = 1.0
                self._set_gains()
                return True
            self._quieter = min(1.0, left / SLEEPY)
        if self._fade:
            if now - self._fade[0] >= self._fade[1]:
                self._finish_fade()
                news = True
        elif self._settings["crossfade"]:
            news = self._cross()
        if self._fade or self._quieter < 1:
            self._set_gains()
        return news

    def _set_gains(self) -> None:
        """Both songs together stay equally loud during a crossfade."""
        part = min(1.0, (time.monotonic() - self._fade[0]) / self._fade[1]) if self._fade else 1.0
        loud = lambda level: max(-90.0, 20 * math.log10(max(1e-5, level * self._quieter)))
        self._mpv["volume-gain"] = loud(math.sin(part * math.pi / 2))
        if self._fade:
            self._spare["volume-gain"] = loud(math.cos(part * math.pi / 2))

    def _cross(self) -> bool:
        """Near the end of a song: get the next one ready, then let them overlap."""
        if self._entry is None or self._next_entry is None or self._mpv.pause or self._settings["repeat"] == "one":
            return False
        length, position, seconds = self._mpv.duration, self._mpv.time_pos, float(self._settings["crossfade"])
        if not length or position is None or length < seconds * 3 or (left := length - position) > seconds + 2:
            return False
        following = self.queue[self._next_index]
        if self._continues(self.current, following):
            return False
        if self._ready != (self._next_index, following):
            files = self._library.files(following)
            if not files:
                return False
            self._spare = self._spare or self._make(controls=False)
            self._spare.pause, self._spare.start = True, "none"
            self._spare.command("loadfile", str(files[0]), "replace")
            self._ready = (self._next_index, following)
        if left > seconds or left < 0.3:
            return False
        old, new, index = self._mpv, self._spare, self._next_index
        while int(old.playlist_count or 0) > 1:
            old.command("playlist-remove", 1)
        self._end("finished")
        self._mpv, self._spare = new, old
        old["media-controls"], new["media-controls"] = "no", "yes"
        self._fade, self._ready = (time.monotonic(), min(seconds, left)), None
        self._set_gains()
        new.pause = False
        self.index, self._entry = index, self._number(0)
        self._begin()
        self._line_up()
        self._remember()
        return True

    def _continues(self, one: int, two: int) -> bool:
        """The next song of the same album. Those may flow into each other by design, so leave them alone."""
        rows = {row["id"]: row for row in self._library.tracks(ids=[one, two])}
        a, b = rows.get(one), rows.get(two)
        return bool(a and b and a["album_id"] and a["album_id"] == b["album_id"] and a["track_no"] and b["track_no"]
                    and ((a["disc_no"] or 1) == (b["disc_no"] or 1) and b["track_no"] == a["track_no"] + 1
                         or (b["disc_no"] or 1) == (a["disc_no"] or 1) + 1 and b["track_no"] == 1))

    def _finish_fade(self) -> None:
        if self._fade:
            self._fade = None
            self._spare.command("stop")
            self._spare["volume-gain"] = 0
            self._set_gains()

    # The two songs in mpv

    def _after(self, index: int, by_user: bool = False) -> int | None:
        repeat = self._settings["repeat"]
        if self._sleep == "song" and not by_user:
            return None
        if repeat == "one" and not by_user:
            return index
        if index + 1 < len(self.queue):
            return index + 1
        if repeat != "off" and self.queue:
            return 0
        if self._settings["autoplay"] and self.current is not None:
            more = self.similar(self.current, set(self.queue[-200:]))
            if more:
                self.queue += more
                self._plain += more
                return index + 1
        return None

    def _open(self, index: int | None, paused: bool = False, position: float = 0) -> None:
        """Play a song. Songs that can't be reached now are passed over."""
        self._finish_fade()
        tried = 0
        while index is not None and tried < len(self.queue):
            files = self._library.files(self.queue[index])
            if files:
                self.index = index
                self._mpv.pause = paused
                self._mpv.start = f"{position:.2f}" if position else "none"
                self._mpv.command("loadfile", str(files[0]), "replace")
                self._entry = self._number(0)
                if not paused:
                    self._begin()
                self._line_up()
                self._remember()
                return
            self._log.info("song.unreachable", track=self.queue[index])
            tried += 1
            index = index + 1 if index + 1 < len(self.queue) else None
        self._halt()

    def _line_up(self) -> None:
        """Give mpv the next song to open early."""
        if self._entry is None:
            return
        while int(self._mpv.playlist_count or 0) > 1:
            self._mpv.command("playlist-remove", 1)
        self._next_entry = self._next_index = None
        index = self._after(self.index)
        for _ in range(len(self.queue)):
            if index is None:
                return
            if files := self._library.files(self.queue[index]):
                self._mpv.command("loadfile", str(files[0]), "append")
                self._next_entry, self._next_index = self._number(1), index
                return
            index = index + 1 if index + 1 < len(self.queue) else None

    def _number(self, place: int) -> int:
        return int(self._mpv._get_property(f"playlist/{place}/id"))

    def _halt(self) -> None:
        self._entry = self._next_entry = self._next_index = None
        self._mpv.command("stop")

    # What mpv tells us

    def _follow(self) -> None:
        while True:
            name, facts = self._events.get()
            if name == "quit":
                return
            try:
                if name == "key":
                    facts()
                    continue
                with self._lock:
                    if self._closed:
                        return
                    news = self._handle(name, facts)
                if news:
                    self._changed()
            except Exception as error:
                self._log.error("player.event_failed", happened=name, exc=error)

    def _handle(self, name: str, facts: dict) -> bool:
        if facts["source"] is not self._mpv:
            return False  # the song that is fading out, or one that is being made ready
        entry = facts.get("playlist_entry_id")
        if name == "start-file" and entry is not None and entry == self._next_entry:
            self._mpv.start = "none"
            self._end("finished")
            self.index, self._entry = self._next_index, entry
            self._begin()
            self._mpv.command("playlist-remove", 0)
            self._line_up()
            self._remember()
            return True
        if name == "end-file" and entry == self._entry:
            reason = facts.get("reason")
            if reason == "error":
                self._log.warning("song.failed", track=self.current, reason=facts.get("file_error"))
                self._end("error")
            if reason in ("eof", "error") and self._next_entry is None:
                self._end("finished")
                self._entry = None
                if self._sleep == "song":
                    self._sleep = None
                return True
            if reason in ("eof", "error") and self._mpv.idle_active:
                # It ended so fast that mpv stopped before it was given the next song.
                self._end("finished")
                self._open(self._next_index)
                return True
        if name == "playback-restart":
            if self._asked_at is not None:
                took = (time.perf_counter() - self._asked_at) * 1000
                self._asked_at = None
                self._log.info("song.sounds", track=self.current, ms=round(took, 1))
            return True
        return False

    # Play history

    def _begin(self) -> None:
        track = self.current
        rows = self._library.tracks(ids=[track])
        self._play = self._library.start_play(track, rows[0]["duration"] if rows else 0, self._origin)
        self._heard = 0.0
        self._count(running=not self._mpv.pause)
        self._log.info("song.start", track=track, title=rows[0]["title"] if rows else "", origin=self._origin)

    def _count(self, running: bool) -> None:
        now = time.monotonic()
        if self._since is not None:
            self._heard += now - self._since
        self._since = now if running else None

    def _end(self, result: str) -> None:
        self._count(running=False)
        if self._play is not None:
            self._library.end_play(self._play, self._heard, result)
            self._log.info("song.end", track=self.current, result=result, seconds=round(self._heard, 1))
            self._play = None

    # Carrying on after a restart

    def _remember(self) -> None:
        write_safely(self._memory, {
            "queue": self.queue, "plain": self._plain, "index": self.index, "origin": self._origin,
            "position": round(self._position(), 1),
        })

    def _remember_last_time(self) -> None:
        saved = read_or(self._memory, None)
        try:
            queue, plain = [int(i) for i in saved["queue"]], [int(i) for i in saved["plain"]]
            index, position = int(saved["index"]), float(saved["position"])
            origin = str(saved["origin"])
        except (TypeError, KeyError, ValueError):
            return
        known = {row["id"] for row in self._library.tracks(ids=list(set(queue)))}
        if not (0 <= index < len(queue)) or not set(queue) <= known or sorted(queue) != sorted(plain):
            return
        self.queue, self._plain, self._origin, self.index = queue, plain, origin, index
        with self._lock:
            if self._library.files(queue[index]):
                self._open(index, paused=True, position=position)
