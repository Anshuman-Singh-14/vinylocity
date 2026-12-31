"""Changes tags: inside the files, or only in the app."""

import base64
import json
import re

from vinylocity import tags
from vinylocity.library import Library, Refused

TEXTS = ("title", "artist", "album", "album_artist", "genre")
NUMBERS = ("track_no", "disc_no", "year")


class Editor:
    def __init__(self, library: Library, scanner, covers, log, changed) -> None:
        self._library, self._scanner, self._covers = library, scanner, covers
        self._log, self._changed = log, changed

    @staticmethod
    def check(changes: dict) -> dict:
        clean = {}
        for name, value in changes.items():
            if name in TEXTS:
                clean[name] = str(value or "").strip()[:500]
                if name in ("title", "artist") and not clean[name]:
                    raise Refused(f"The {name} can't be empty.")
            elif name in NUMBERS:
                if value in (None, ""):
                    clean[name] = None
                elif re.fullmatch(r"\d{1,4}", str(value)):
                    clean[name] = int(value)
                else:
                    raise Refused("Track, disc and year have to be numbers.")
            else:
                raise Refused(f"{name} can't be changed.")
        return clean

    def change(self, tracks: list[int], changes: dict, in_files: bool, cover: str | None = None) -> dict:
        """Change songs. A copy that can't be reached now gets the change in the app only."""
        changes = self.check(changes)
        picture = base64.b64decode(cover) if cover else None
        name = tags.save_cover(picture, self._covers) if picture else None
        if picture and not name:
            raise Refused("That picture can't be opened.")
        roots, failed = self._library.roots(), []
        with self._scanner.working:
            for track in tracks:
                for file in self._library.db.all("SELECT * FROM files WHERE track_id = ?", track):
                    root = roots.get(file["source_id"])
                    try:
                        if in_files and root is not None:
                            tags.write(root / file["path"], changes, picture)
                            self._library.db.run("DELETE FROM edits WHERE source_id = ? AND path = ?",
                                                 file["source_id"], file["path"])
                        else:
                            self._remember(file, changes | ({"cover": name} if name else {}))
                        if root is not None:
                            self._scanner.add(file["source_id"], root / file["path"])
                    except PermissionError:
                        failed.append({"file": file["path"], "reason": "it's playing now, or write-protected"})
                    except Exception as error:
                        self._log.error("tags.failed", file=file["path"], exc=error)
                        failed.append({"file": file["path"], "reason": str(error)})
        self._log.info("tags.changed", songs=len(tracks), fields=sorted(changes), in_files=in_files, failed=len(failed))
        self._changed("library")
        return {"failed": failed}

    def _remember(self, file: dict, changes: dict) -> None:
        old = self._library.db.one("SELECT data FROM edits WHERE source_id = ? AND path = ?", file["source_id"], file["path"])
        data = (json.loads(old["data"]) if old else {}) | changes
        if data.get("title") and data.get("album"):
            data["needs_info"] = False
        if data.get("cover"):
            data["colors"] = (self._covers / f"{data['cover']}.json").read_text()
        self._library.db.run("INSERT OR REPLACE INTO edits VALUES (?, ?, ?)", file["source_id"], file["path"], json.dumps(data))
