"""Keeps the library the same as the folders. Reads only; never changes a file."""

import os
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Lock, Thread

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from vinylocity import drives, tags
from vinylocity.library import Library

MANY = 60  # from here on, reading tags moves to other processes, so the app stays quick
BATCH = 24
PROCESSES = 2
QUIET = 2.0  # seconds without changes before a changed folder is scanned
CHECK_DRIVES = 3.0


def walk(root: Path, extensions=frozenset(tags.EXTENSIONS)) -> tuple[dict[str, tuple[int, float]], list[str]]:
    """Music files with size and time, and the folders that couldn't be opened."""
    found, failed, waiting = {}, [], [root]
    while waiting:
        folder = waiting.pop()
        try:
            for entry in os.scandir(folder):
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in ("$RECYCLE.BIN", "System Volume Information"):
                        waiting.append(Path(entry.path))
                elif os.path.splitext(entry.name)[1].lower() in extensions:
                    stat = entry.stat()
                    found[os.path.relpath(entry.path, root)] = (stat.st_size, stat.st_mtime)
        except OSError:
            failed.append("" if folder == root else os.path.relpath(folder, root) + "\\")
    return found, failed


class Scanner:
    def __init__(self, library: Library, covers: Path, log, changed: Callable[[str], None]) -> None:
        covers.mkdir(parents=True, exist_ok=True)
        self._library, self._covers, self._log, self._changed = library, covers, log, changed
        self._jobs: Queue[int] = Queue()
        self._stop = Event()
        self._lock = Lock()
        self._waiting: dict[int, float] = {}  # changed sources, and when to scan them
        self._observer = Observer()
        self._watches: dict[int, object] = {}
        self.working = Lock()  # held during a scan, and while files are being moved
        self.after: Callable[[int], None] = lambda source: None
        self.progress: dict | None = None  # {"done", "total"} during a scan

    def start(self) -> None:
        self._observer.start()
        Thread(target=self._work, name="scanner", daemon=True).start()
        Thread(target=self._watch, name="drives", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._observer.stop()

    def ask(self, source: int | None = None) -> None:
        """Scan one source, or all of them, soon."""
        for one in [source] if source else self._library.roots():
            self._jobs.put(one)

    # In the background

    def _work(self) -> None:
        while not self._stop.is_set():
            try:
                source = self._jobs.get(timeout=0.5)
            except Empty:
                continue
            try:
                self.scan(source)
                self.after(source)
            except Exception as error:
                self._log.error("scan.failed", source=source, exc=error)
            finally:
                self.progress = None
                self._changed("scan")

    def _watch(self) -> None:
        letters, next_look = None, 0.0
        while not self._stop.wait(0.5):
            now = time.monotonic()
            with self._lock:
                ready = [s for s, due in self._waiting.items() if due <= now]
                for source in ready:
                    del self._waiting[source]
            for source in ready:
                self._jobs.put(source)
            if now >= next_look:
                next_look = now + CHECK_DRIVES
                if (current := drives.letters()) != letters:
                    letters = current
                    before = set(self._library.roots())
                    if self._library.check_sources():
                        after = set(self._library.roots())
                        self._log.info("sources.changed", came=sorted(after - before), left=sorted(before - after))
                        for source in after - before:
                            self._jobs.put(source)
                        self._changed("library")
                self._follow_folders()

    def _follow_folders(self) -> None:
        roots = self._library.roots()
        for source in set(self._watches) - set(roots):
            try:
                self._observer.unschedule(self._watches.pop(source))
            except Exception as error:  # the drive it watched is gone
                self._log.debug("watch.stop", source=source, exc=error)
        for source in set(roots) - set(self._watches):
            try:
                self._watches[source] = self._observer.schedule(
                    _Touched(self, source), str(roots[source]), recursive=True
                )
                self.touched(source)  # something may have changed just before the watching began
            except OSError as error:
                self._log.warning("watch.failed", source=source, exc=error)
                self._watches[source] = None

    def touched(self, source: int) -> None:
        with self._lock:
            self._waiting[source] = time.monotonic() + QUIET

    # One scan

    def scan(self, source: int) -> dict:
        root = self._library.roots().get(source)
        if root is None:
            return {}
        with self.working, self._log.span("scan", "info", source=source) as result:
            found, failed = walk(root)
            known = self._library.known_files(source)
            new = [path for path, facts in found.items() if known.get(path) != facts]
            # Files in a folder that wouldn't open aren't gone, just out of reach.
            gone = [p for p in known if p not in found and not any(p.startswith(f) for f in failed)]
            broken = self._read(source, root, new) if new else 0
            if gone and root.is_dir():
                self._library.forget_files(source, gone)
            result.update(files=len(found), new=len(new), gone=len(gone), broken=broken,
                          closed_folders=len(failed))
        if new or gone:
            self._changed("library")
        return result

    def _read(self, source: int, root: Path, paths: list[str]) -> int:
        self.progress = {"done": 0, "total": len(paths)}
        self._changed("scan")
        batches = [paths[i : i + BATCH] for i in range(0, len(paths), BATCH)]
        asked = [[str(root / path) for path in batch] for batch in batches]
        if len(paths) < MANY:
            return self._save(source, batches, (tags.read_many(a, str(self._covers)) for a in asked))
        with ProcessPoolExecutor(PROCESSES) as pool:
            answers = pool.map(tags.read_many, asked, [str(self._covers)] * len(asked))
            return self._save(source, batches, answers)

    def _save(self, source: int, batches, answers) -> int:
        broken, shown = 0, 0.0
        for batch, answer in zip(batches, answers):
            if self._stop.is_set():
                break
            with self._library.db.transaction():
                for path, facts in zip(batch, answer):
                    if "error" in facts:
                        broken += 1
                        self._log.warning("file.unreadable", file=path, reason=facts["error"])
                        continue
                    facts["colors"] = self._colors(facts["cover"])
                    self._library.add_file(source, path, facts)
            self.progress = {"done": self.progress["done"] + len(batch), "total": self.progress["total"]}
            self._changed("scan")
            if time.monotonic() - shown > 2:  # let albums appear during a long scan
                shown = time.monotonic()
                self._changed("library")
        return broken

    def _colors(self, cover: str | None) -> str | None:
        return (self._covers / f"{cover}.json").read_text() if cover else None

    def add(self, source: int, path: Path) -> int:
        """Add one file straight away. Gives its track."""
        facts = tags.read(str(path), str(self._covers))
        facts["colors"] = self._colors(facts["cover"])
        return self._library.add_file(source, os.path.relpath(path, self._library.roots()[source]), facts)


class _Touched(FileSystemEventHandler):
    def __init__(self, scanner: Scanner, source: int) -> None:
        self._scanner, self._source = scanner, source

    def on_any_event(self, event) -> None:
        if event.event_type in ("created", "modified", "moved", "deleted"):
            self._scanner.touched(self._source)
