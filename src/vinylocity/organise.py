"""Tidies, merges and removes files. Only ever when the user asks for it.

Nothing is overwritten, every move is written down so it can be undone, and originals only go to
the Recycle Bin.
"""

import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

from vinylocity import drives
from vinylocity.library import Library, Refused

FIXED = 3  # what Windows calls a drive that has a Recycle Bin
RESERVED = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}
DEFAULT = "{album_artist}/{year} - {album}/{track} - {title}"


def safe(name: str) -> str:
    """A name Windows accepts for a file or folder."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:100].strip(" .") or "_"
    return f"_{name}" if name.split(".")[0].lower() in RESERVED else name


def place(track: dict, suffix: str, pattern: str = DEFAULT) -> Path:
    """Where a song belongs. What a song doesn't have is left out, with the dash next to it."""
    number = f"{track['track_no']:02}" if track["track_no"] else ""
    if number and (track["disc_no"] or 1) > 1:
        number = f"{track['disc_no']}-{number}"
    values = {
        "artist": track["artist"], "album_artist": track["album_artist"] or track["artist"],
        "album": track["album"] or "Singles", "title": track["title"], "track": number,
        "year": str(track["year"] or "") if track["album"] else "", "genre": track["genre"] or "",
    }
    parts = []
    for part in re.split(r"[/\\]+", pattern):
        for name, value in values.items():
            if not value:
                part = re.sub(r"\{%s\}\s*[-.]?\s*" % name, "", part)
        text = re.sub(r"\{(\w+)\}", lambda found: values.get(found[1], ""), part).strip(" -")
        if text:
            parts.append(safe(text))
    return Path(*parts[:-1], parts[-1] + suffix)


def recycle(path: Path) -> None:
    """Never deletes for good: a drive without a Recycle Bin is refused."""
    if drives.kernel32.GetDriveTypeW(path.drive + "\\") != FIXED:
        raise Refused(f"{path.drive} has no Recycle Bin, so nothing was removed. Delete those files yourself.")
    from send2trash import send2trash

    send2trash(str(path))


class Organiser:
    def __init__(self, library: Library, scanner, copies, settings, log, changed) -> None:
        self._library, self._scanner, self._copies = library, scanner, copies
        self._settings, self._log, self._changed = settings, log, changed

    @contextmanager
    def _alone(self):
        """Scans and moves take turns, so one never sees the other half done."""
        if not self._scanner.working.acquire(timeout=5):
            raise Refused("Your music is being scanned. Try again when that is done.")
        try:
            yield
        finally:
            self._scanner.working.release()

    def _root(self, source: int) -> Path:
        root = self._library.roots().get(source)
        if root is None:
            raise Refused("That drive isn't connected.")
        return root

    # Tidying one source

    def preview(self, source: int) -> list[dict]:
        """Every move that would make a source tidy: {"old", "new"}."""
        self._root(source)
        rows = self._library.db.all("SELECT path, track_id FROM files WHERE source_id = ? ORDER BY path", source)
        tracks = {t["id"]: t for t in self._library.tracks(ids=list({r["track_id"] for r in rows}))}
        taken = {row["path"].casefold() for row in rows}
        moves = []
        for row in rows:
            track, old = tracks[row["track_id"]], row["path"]
            if track["artist"] == "Unknown artist":
                continue  # there is nothing to sort it by
            wanted = place(track, Path(old).suffix.lower(), self._settings["pattern"])
            new, number = str(wanted), 2
            taken.discard(old.casefold())
            while new.casefold() in taken:
                new = str(wanted.with_stem(f"{wanted.stem} ({number})"))
                number += 1
            taken.add(new.casefold())
            if new != old:
                moves.append({"old": old, "new": new})
        return moves

    def tidy(self, source: int) -> dict:
        with self._alone():
            moves = self.preview(source)
            batch = (self._library.db.one("SELECT MAX(batch) n FROM moves")["n"] or 0) + 1
            return self._move(source, moves, batch)

    def after_scan(self, source: int) -> None:
        """Sources in "organised" mode stay tidy by themselves."""
        row = self._library.db.one("SELECT mode FROM sources WHERE id = ?", source)
        if row and row["mode"] == "organised" and source in self._library.roots() and self.preview(source):
            self.tidy(source)

    def set_mode(self, source: int, mode: str) -> dict:
        if mode not in ("leave", "organised"):
            raise Refused("Unknown choice.")
        result = self.tidy(source) if mode == "organised" else {"moved": 0, "failed": []}
        self._library.db.run("UPDATE sources SET mode = ? WHERE id = ?", mode, source)
        self._changed("library")
        return result

    def _move(self, source: int, moves: list[dict], batch: int | None) -> dict:
        root, db, failed, moved = self._root(source), self._library.db, [], 0
        for move in moves:
            old, new = root / move["old"], root / move["new"]
            try:
                new.parent.mkdir(parents=True, exist_ok=True)
                if new.exists() and not (old.exists() and os.path.samefile(old, new)):
                    raise FileExistsError(f"{new} already exists")
                os.rename(old, new)
            except OSError as error:
                self._log.warning("move.failed", old=str(old), new=str(new), exc=error)
                failed.append({"file": move["old"], "reason": "it's being used" if isinstance(error, PermissionError) else str(error.strerror or error)})
                continue
            words = old.with_suffix(".lrc")
            if words.exists() and not new.with_suffix(".lrc").exists():
                os.rename(words, new.with_suffix(".lrc"))
            with db.transaction():
                for table in ("files", "edits"):
                    db.run(f"UPDATE {table} SET path = ? WHERE source_id = ? AND path = ?", move["new"], source, move["old"])
                if batch:
                    db.run("INSERT INTO moves (batch, at, source_id, old, new) VALUES (?, ?, ?, ?, ?)",
                           batch, time.time(), source, move["old"], move["new"])
            moved += 1
            self._tidy_folder(root, old.parent, new.parent)
        self._log.info("files.moved", source=source, moved=moved, failed=len(failed))
        self._changed("library")
        return {"moved": moved, "failed": failed}

    @staticmethod
    def _tidy_folder(root: Path, old: Path, new: Path) -> None:
        """When the last song has left a folder, its pictures and notes follow. Then it can go."""
        from vinylocity.tags import EXTENSIONS

        if old == new or old == root or not old.is_dir():
            return
        left = list(old.iterdir())
        if any(item.is_dir() or item.suffix.lower() in EXTENSIONS for item in left):
            return
        for item in left:
            if not (new / item.name).exists():
                os.rename(item, new / item.name)
        while old != root and old.is_dir() and not any(old.iterdir()):
            old.rmdir()
            old = old.parent

    def last(self) -> dict | None:
        """The newest tidying that can be undone."""
        return self._library.db.one(
            "SELECT batch, COUNT(*) files, MAX(at) at, source_id FROM moves GROUP BY batch ORDER BY batch DESC LIMIT 1")

    def undo(self) -> dict:
        last = self.last()
        if not last:
            raise Refused("There is nothing to undo.")
        # Otherwise the next scan would tidy it all again.
        self._library.db.run("UPDATE sources SET mode = 'leave' WHERE id = ?", last["source_id"])
        rows = self._library.db.all("SELECT id, old, new FROM moves WHERE batch = ? ORDER BY id DESC", last["batch"])
        with self._alone():
            result = self._move(last["source_id"], [{"old": r["new"], "new": r["old"]} for r in rows], None)
        stuck = {item["file"] for item in result["failed"]}
        for row in rows:
            if row["new"] not in stuck:
                self._library.db.run("DELETE FROM moves WHERE id = ?", row["id"])
        return result

    # Merging sources into the home folder

    def merge_preview(self, sources: list[int]) -> dict:
        home = self._copies.home()[0]
        copy, size, already = [], 0, 0
        for source in sources:
            if source == home["id"]:
                raise Refused("The home folder can't be merged into itself.")
            self._root(source)
            for file in self._library.db.all("SELECT * FROM files WHERE source_id = ?", source):
                if self._safe_at_home(file, home["id"]):
                    already += 1
                else:
                    copy.append({"track": file["track_id"], "source": source, "path": file["path"]})
                    size += file["size"]
        return {"copy": len(copy), "size": size, "already": already, "home": home["path"], "files": copy}

    def _safe_at_home(self, file: dict, home: int) -> Path | None:
        """The copy in the home folder, if it is there and at least as good."""
        root = self._library.roots().get(home)
        for other in self._library.db.all(
            "SELECT path, size FROM files WHERE track_id = ? AND source_id = ? AND lossless >= ?"
            " AND (lossless OR COALESCE(bitrate, 0) >= ?)",
            file["track_id"], home, file["lossless"], (file["bitrate"] or 0) * 0.95,
        ):
            path = root / other["path"]
            if path.is_file() and path.stat().st_size == other["size"]:
                return path
        return None

    def merge(self, sources: list[int]) -> int:
        roots = self._library.roots()
        wanted = self.merge_preview(sources)["files"]
        return self._copies.start([(f["track"], roots[f["source"]] / f["path"]) for f in wanted])

    def originals(self, sources: list[int]) -> list[tuple[Path, int]]:
        """Files that are safely in the home folder too, so the original isn't needed any more."""
        home, roots = self._copies.home()[0], self._library.roots()
        return [
            (roots[source] / file["path"], file["size"])
            for source in sources if source != home["id"] and source in roots
            for file in self._library.db.all("SELECT * FROM files WHERE source_id = ?", source)
            if self._safe_at_home(file, home["id"])
        ]

    def recycle_originals(self, sources: list[int]) -> dict:
        done, failed = 0, 0
        with self._alone():
            for path, _ in self.originals(sources):
                try:
                    recycle(path)
                    done += 1
                except Refused:
                    raise
                except Exception as error:
                    failed += 1
                    self._log.warning("recycle.failed", file=str(path), exc=error)
        self._log.info("originals.recycled", files=done, failed=failed)
        for source in sources:
            self._scanner.ask(source)
        return {"recycled": done, "failed": failed}

    def recycle_copy(self, track: int, file: int) -> None:
        """Put one copy of a song in the Recycle Bin. The last one that can be reached always stays."""
        copy = self._library.copy(track, file)
        if not any(c["available"] and c["id"] != file for c in self._library.copies(track)):
            raise Refused("This is the only file of this song that can be reached now.")
        with self._alone():
            recycle(Path(copy["path"]))
            self._library.db.run("DELETE FROM files WHERE id = ?", file)
        self._log.info("copy.recycled", file=copy["path"])
        self._changed("library")

    def remove_kept(self, track: int) -> None:
        """Remove a copy that was kept on this PC, if the original is still on the other drive."""
        db = self._library.db
        kept = db.all("SELECT * FROM files WHERE track_id = ? AND kept", track)
        if not kept or not db.one("SELECT 1 FROM files WHERE track_id = ? AND NOT kept", track):
            raise Refused("This is the only copy, so it stays.")
        for file in kept:
            recycle(self._root(file["source_id"]) / file["path"])
            self._library.forget_files(file["source_id"], [file["path"]])
        self._changed("library")
