"""Keeps copies of songs from an external drive on this PC."""

import hashlib
import shutil
from collections.abc import Callable
from pathlib import Path
from queue import Queue
from threading import Thread

from vinylocity.library import Library, Refused
from vinylocity.organise import place
from vinylocity.scanner import Scanner

SPARE = 1024**3  # always leave this many bytes free


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "blake2b").hexdigest()


class Copies:
    def __init__(self, library: Library, scanner: Scanner, settings, log, changed: Callable[[dict], None]) -> None:
        self._library, self._scanner, self._settings = library, scanner, settings
        self._log, self._changed = log, changed
        self._jobs: Queue[tuple[list[tuple[int, Path]], bool]] = Queue()
        Thread(target=self._work, name="copies", daemon=True).start()

    def home(self) -> tuple[dict, Path]:
        """The folder on this PC that new files go into."""
        home = self._library.home()
        root = self._library.roots().get(home["id"]) if home else None
        if root is None or home["external"]:
            raise Refused("Choose a folder on this PC as home first, in Settings.")
        return home, root

    def wanted(self, tracks: list[int]) -> tuple[list[int], int]:
        """Which songs aren't on the PC yet, and how many bytes they need."""
        rows = [t for t in self._library.tracks(ids=tracks) if not t["on_pc"] and t["available"]]
        size = sum(files[0].stat().st_size for t in rows if (files := self._library.files(t["id"])))
        return [t["id"] for t in rows], size

    def keep(self, tracks: list[int]) -> int:
        """Copy songs from an external drive to the home folder. Gives how many."""
        self.home()
        return self.start([(t, self._library.files(t)[0]) for t in self.wanted(tracks)[0]], kept=True)

    def start(self, files: list[tuple[int, Path]], kept: bool = False) -> int:
        """Copy files to the home folder in the background."""
        size = sum(path.stat().st_size for _, path in files)
        if size + SPARE > shutil.disk_usage(self.home()[1]).free:
            raise Refused("There isn't enough free space on this PC.")
        if files:
            self._jobs.put((files, kept))
        return len(files)

    def _work(self) -> None:
        while True:
            (files, kept), failed = self._jobs.get(), 0
            for done, (track, origin) in enumerate(files):
                self._changed({"done": done, "total": len(files), "failed": failed})
                try:
                    self.copy(track, origin, kept)
                except Exception as error:
                    failed += 1
                    self._log.error("copy.failed", track=track, exc=error)
            self._changed({"done": len(files), "total": len(files), "failed": failed})

    def copy(self, track: int, origin: Path, kept: bool = False) -> Path:
        return self.bring_in(origin, self._library.tracks(ids=[track])[0], kept)

    def bring_in(self, origin: Path, facts: dict, kept: bool = False) -> Path:
        """Copy one file into the home folder, under a tidy name, and add it to the library."""
        home, root = self.home()
        wanted = root / place(facts, origin.suffix.lower(), self._settings["pattern"])
        with self._scanner.working, self._log.span("copy", "info", to=str(wanted)):
            wanted.parent.mkdir(parents=True, exist_ok=True)
            part = wanted.with_name(wanted.name + ".part")
            try:
                shutil.copy2(origin, part)
                if digest(part) != digest(origin):
                    raise OSError("the copy is not the same as the original")
                target, number = wanted, 2
                while True:
                    try:
                        part.rename(target)  # on Windows this never replaces a file
                        break
                    except FileExistsError:
                        target = wanted.with_stem(f"{wanted.stem} ({number})")
                        number += 1
            finally:
                part.unlink(missing_ok=True)
            words = origin.with_suffix(".lrc")
            if words.exists() and not target.with_suffix(".lrc").exists():
                shutil.copy2(words, target.with_suffix(".lrc"))
            self._scanner.add(home["id"], target)
            if kept:
                self._library.db.run("UPDATE files SET kept = 1 WHERE source_id = ? AND path = ?",
                                     home["id"], str(target.relative_to(root)))
        return target
