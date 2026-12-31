"""What music there is, and every question the app asks about it."""

import json
import os
import random
import re
import time
import unicodedata
from pathlib import Path
from threading import Lock

from vinylocity import drives
from vinylocity.db import Database


class Refused(Exception):
    """The message is shown to the user."""


def plain(text: str) -> str:
    """For comparing and searching: "Björk " and "bjork" are the same."""
    letters = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def for_sorting(text: str) -> str:
    text = plain(text)
    return re.sub(r"^(the|a|an) (?=\S)", "", text) or text


def main_artist(artist: str) -> str:
    """Without guests, so one featured artist doesn't split an album in two."""
    return re.split(r"\s+[(\[]?(?:feat\.?|ft\.?|featuring)\s", artist, maxsplit=1, flags=re.I)[0]


SAME_LENGTH = 3  # seconds two copies of a song may differ
COUNTED = "seconds >= MIN(240, duration / 2) AND seconds > 0"  # when a play counts as one

# "%s" is the list of sources that can be reached now.
TRACKS = f"""
SELECT t.id, t.title, t.artist, t.album_id, a.title album, a.artist album_artist, t.track_no,
    t.disc_no, COALESCE(t.year, a.year) year, t.genre, t.duration, COALESCE(t.cover, a.cover) cover,
    t.favourite_at IS NOT NULL favourite, t.added_at, f.lossless, f.codec, f.bitrate,
    f.sample_rate, f.bit_depth, f.available, f.on_pc, f.suspicious, f.needs_info, f.kept, f.files,
    COALESCE(p.plays, 0) plays, p.last_played
FROM tracks t
JOIN (SELECT track_id, MAX(lossless) lossless, codec, bitrate, sample_rate, bit_depth,
        MAX(COALESCE(verdict, '') IN ('suspicious', 'upsampled')) suspicious,
        MAX(needs_info) needs_info, COUNT(*) files, MAX(kept) kept, MAX(source_id IN (%s)) available,
        MAX(source_id IN (SELECT id FROM sources WHERE NOT external)) on_pc
      FROM files GROUP BY track_id) f ON f.track_id = t.id
LEFT JOIN albums a ON a.id = t.album_id
LEFT JOIN (SELECT track_id, SUM({COUNTED}) plays, MAX(started_at) last_played
      FROM plays GROUP BY track_id) p ON p.track_id = t.id
"""
ALBUMS = f"SELECT x.*, c.colors FROM (SELECT a.id, a.title, a.artist, a.year, a.genre, a.cover, " \
    "a.added_at, a.sort_title, a.sort_artist, COUNT(*) tracks, SUM(t.duration) duration, " \
    "MIN(f.lossless) lossless, MAX(f.available) available, MAX(f.sample_rate) sample_rate, " \
    "MAX(f.bit_depth) bit_depth, SUM(COALESCE(p.plays, 0)) plays, MAX(p.last_played) last_played " \
    "FROM albums a JOIN tracks t ON t.album_id = a.id " \
    "JOIN (SELECT track_id, MAX(lossless) lossless, MAX(sample_rate) sample_rate, " \
    "MAX(bit_depth) bit_depth, MAX(source_id IN (%s)) available FROM files GROUP BY track_id) f " \
    f"ON f.track_id = t.id LEFT JOIN (SELECT track_id, SUM({COUNTED}) plays, " \
    "MAX(started_at) last_played FROM plays GROUP BY track_id) p ON p.track_id = t.id " \
    "GROUP BY a.id) x LEFT JOIN covers c ON c.hash = x.cover"

# Each way to sort, and its natural direction. The page can only pick from these.
SORTS = {
    "title": "sort_title", "artist": "sort_artist", "year": "year", "added": "added_at DESC",
    "played": "last_played DESC", "plays": "plays DESC", "duration": "duration DESC",
    "quality": "lossless DESC, bit_depth DESC, sample_rate DESC",
}
FILTERS = {
    "lossless": "lossless = 1", "available": "available = 1", "never": "plays = 0",
    "recent": "added_at > unixepoch() - 30 * 86400", "favourite": "favourite = 1",
    "suspicious": "suspicious = 1", "info": "needs_info = 1", "kept": "kept = 1",
}


def order(sort: str, then: str, reverse: bool, last: str) -> str:
    parts = SORTS[sort].split(", ")
    if reverse:
        parts = [p.removesuffix(" DESC") if p.endswith(" DESC") else p + " DESC" for p in parts]
    if then and then != sort:
        parts += SORTS[then].split(", ")
    return " ORDER BY " + ", ".join(f"{part} NULLS LAST" for part in [*parts, *last.split(", ")])


def where(filters: list[str], allowed=FILTERS) -> str:
    chosen = [allowed[name] for name in filters if name in allowed]
    return " WHERE " + " AND ".join(chosen) if chosen else ""


class Library:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.db_folder = Path(".")  # where the app keeps its data
        self._lock = Lock()
        self._roots: dict[int, Path] = {}  # sources that can be reached now
        self.check_sources()

    # Sources

    def check_sources(self) -> bool:
        """Look which sources can be reached. True if that changed."""
        roots = {}
        for source in self.db.all("SELECT * FROM sources"):
            if found := drives.locate(source["path"], source["serial"]):
                roots[source["id"]] = found
        with self._lock:
            changed, self._roots = roots != self._roots, roots
        return changed

    def roots(self) -> dict[int, Path]:
        with self._lock:
            return dict(self._roots)

    def _reachable(self) -> str:
        return ",".join(map(str, self.roots())) or "-1"  # no source has this number

    def sources(self) -> list[dict]:
        roots = self.roots()
        rows = self.db.all(
            "SELECT s.id, s.path, s.external, s.home, s.mode, COUNT(DISTINCT f.track_id) tracks,"
            " COALESCE(SUM(f.size), 0) size FROM sources s LEFT JOIN files f ON f.source_id = s.id"
            " GROUP BY s.id ORDER BY s.home DESC, s.external, s.path"
        )
        return [
            row | {"path": str(roots.get(row["id"], row["path"])), "available": row["id"] in roots}
            for row in rows
        ]

    def add_source(self, path: str, home: bool = False) -> int:
        folder = Path(os.path.abspath(path))
        if not folder.is_dir():
            raise Refused("That folder doesn't exist, or can't be opened.")
        for root in self.roots().values():
            if folder == root:
                raise Refused("That folder is already in your library.")
            if folder.is_relative_to(root) or root.is_relative_to(folder):
                raise Refused(f"That overlaps with {root}, which is already in your library.")
        drive = folder.drive + "\\"
        external = drives.is_external(drive)
        home = home or (not external and not self.home())
        with self.db.transaction():
            if home:
                self.db.run("UPDATE sources SET home = 0")
            new = self.db.run(
                "INSERT INTO sources (path, serial, external, home) VALUES (?, ?, ?, ?)",
                str(folder), drives.serial(drive), external, home,
            )
        self.check_sources()
        return new

    def remove_source(self, source: int) -> None:
        """Forget a source. The files themselves are never touched."""
        self.db.run("DELETE FROM sources WHERE id = ?", source)
        self.check_sources()

    def set_home(self, source: int) -> None:
        self.db.run("UPDATE sources SET home = (id = ?)", source)

    def home(self) -> dict | None:
        return self.db.one("SELECT * FROM sources WHERE home")

    # Adding what the scanner found

    def add_file(self, source: int, path: str, tags: dict) -> int:
        """Save one file, new or changed. Gives its track."""
        db, now = self.db, time.time()
        if edit := db.one("SELECT data FROM edits WHERE source_id = ? AND path = ?", source, path):
            tags = tags | json.loads(edit["data"])
        owner = tags["album_artist"] or main_artist(tags["artist"])
        album_id = None
        with db.transaction():
            if tags["cover"]:
                db.run("INSERT OR IGNORE INTO covers VALUES (?, ?)", tags["cover"], tags["colors"])
            if tags["album"]:
                key = f"{plain(owner)}|{plain(tags['album'])}"
                db.run(
                    "INSERT INTO albums (key, title, artist, sort_title, sort_artist, year, genre,"
                    " cover, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (key) DO UPDATE"
                    " SET title = excluded.title, artist = excluded.artist,"
                    " cover = COALESCE(cover, excluded.cover), year = COALESCE(year, excluded.year),"
                    " genre = COALESCE(genre, excluded.genre)",
                    key, tags["album"], owner, for_sorting(tags["album"]), for_sorting(owner),
                    tags["year"], tags["genre"], tags["cover"], now,
                )
                album_id = db.one("SELECT id FROM albums WHERE key = ?", key)["id"]
                key += f"|{tags['disc_no'] or 1}|{tags['track_no'] or 0}|{plain(tags['title'])}"
            else:
                key = f"{plain(tags['artist'])}||{plain(tags['title'])}|{round(tags['duration'])}"

            old = db.one("SELECT id, track_id FROM files WHERE source_id = ? AND path = ?", source, path)
            same, key = self._same_song(key, tags["duration"], old["id"] if old else None)
            if same:
                track = same["id"]
            elif old and self._copies(old["track_id"]) == 1:
                track = old["track_id"]  # its tags were edited
            else:
                track = db.run(
                    "INSERT INTO tracks (key, title, artist, sort_title, sort_artist, search, added_at)"
                    " VALUES (?, '', '', '', '', '', ?)", key, now,
                )
            better = db.one(
                "SELECT 1 FROM files WHERE track_id = ? AND lossless > ? AND NOT (source_id = ?"
                " AND path = ?)", track, tags["lossless"], source, path,
            )
            if not better:
                db.run(
                    "UPDATE tracks SET key = ?, album_id = ?, title = ?, artist = ?, sort_title = ?,"
                    " sort_artist = ?, search = ?, track_no = ?, disc_no = ?, year = ?, genre = ?,"
                    " duration = ?, cover = ? WHERE id = ?",
                    key, album_id, tags["title"], tags["artist"], for_sorting(tags["title"]),
                    for_sorting(tags["artist"]),
                    plain(f"{tags['title']} {tags['artist']} {tags['album']} {owner}"),
                    tags["track_no"], tags["disc_no"], tags["year"], tags["genre"],
                    tags["duration"], tags["cover"], track,
                )
            db.run(
                "INSERT INTO files (source_id, path, track_id, size, mtime, codec, lossless, bitrate,"
                " sample_rate, bit_depth, needs_info, duration) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT"
                " (source_id, path) DO UPDATE SET track_id = excluded.track_id, size = excluded.size,"
                " mtime = excluded.mtime, codec = excluded.codec, lossless = excluded.lossless,"
                " bitrate = excluded.bitrate, sample_rate = excluded.sample_rate,"
                " bit_depth = excluded.bit_depth, needs_info = excluded.needs_info, duration = excluded.duration,"
                # A changed file has to be checked again.
                " verdict = CASE WHEN size = excluded.size THEN verdict END",
                source, path, track, tags["size"], tags["mtime"], tags["codec"], tags["lossless"],
                tags["bitrate"], tags["sample_rate"], tags["bit_depth"], tags.get("needs_info", False), tags["duration"],
            )
            if old and old["track_id"] != track and not self._copies(old["track_id"]):
                self._merge(old["track_id"], track)
        return track

    def _same_song(self, key: str, duration: float, file: int | None) -> tuple[dict | None, str]:
        """The track this file is a copy of, if any, and the key to save it under.

        Labels can be wrong, above all on downloads. Files with the same names but another length are
        different recordings, so they become separate tracks instead of one hiding the other.
        """
        same = self.db.all(
            "SELECT t.id, t.key, MIN(ABS(COALESCE(f.duration, t.duration) - ?)) apart FROM tracks t"
            " LEFT JOIN files f ON f.track_id = t.id AND f.id IS NOT ?"
            " WHERE t.key = ? OR substr(t.key, 1, ?) = ? GROUP BY t.id ORDER BY apart IS NULL, apart",
            duration, file, key, len(key) + 5, f"{key}|len:")
        for track in same:
            if track["apart"] is None or track["apart"] <= SAME_LENGTH:
                return track, track["key"]
        return None, f"{key}|len:{round(duration)}" if same else key

    def _copies(self, track: int) -> int:
        return self.db.one("SELECT COUNT(*) n FROM files WHERE track_id = ?", track)["n"]

    def _merge(self, old: int, new: int) -> None:
        """The file of one track turned out to be another, so its history moves along."""
        for table in ("plays", "playlist_tracks"):
            self.db.run(f"UPDATE {table} SET track_id = ? WHERE track_id = ?", new, old)
        self.db.run(
            "UPDATE tracks SET favourite_at = COALESCE(favourite_at, (SELECT favourite_at FROM tracks"
            " WHERE id = ?)) WHERE id = ?", old, new,
        )
        self.db.run("DELETE FROM lyrics WHERE track_id = ?", old)
        self.db.run("UPDATE OR IGNORE sounds SET track_id = ? WHERE track_id = ?", new, old)
        self.db.run("UPDATE OR IGNORE blocked SET track_id = ? WHERE track_id = ?", new, old)
        self.db.run("DELETE FROM tracks WHERE id = ?", old)

    def known_files(self, source: int) -> dict[str, tuple[int, float]]:
        rows = self.db.all("SELECT path, size, mtime FROM files WHERE source_id = ?", source)
        return {row["path"]: (row["size"], row["mtime"]) for row in rows}

    def forget_files(self, source: int, paths: list[str]) -> None:
        with self.db.transaction():
            for path in paths:
                self.db.run("DELETE FROM files WHERE source_id = ? AND path = ?", source, path)

    # Lists

    def tracks(self, sort="artist", then="", reverse=False, filters=(), album=None, artist=None,
               playlist=None, ids=None) -> list[dict]:
        sql, values = TRACKS % self._reachable(), []
        if playlist is not None:
            rows = {t["id"]: t for t in self._tracks_from(sql, "")}
            return [
                rows[row["track_id"]] | {"entry": row["id"]}
                for row in self.db.all(
                    "SELECT id, track_id FROM playlist_tracks WHERE playlist_id = ? ORDER BY position, id",
                    playlist,
                )
                if row["track_id"] in rows
            ]
        if ids is not None:
            marks = ",".join(str(int(i)) for i in ids) or "NULL"
            rows = {t["id"]: t for t in self._tracks_from(sql + f" WHERE t.id IN ({marks})", "")}
            return [rows[i] for i in ids if i in rows]
        if album is not None:
            sql, values = sql + " WHERE t.album_id = ?", [album]
            return self._tracks_from(sql, " ORDER BY COALESCE(t.disc_no, 1), t.track_no, t.title", *values)
        if artist is not None:
            sql, values = sql + " WHERE t.artist = ? OR a.artist = ?", [artist, artist]
        sql = f"SELECT * FROM (SELECT x.*, s.sort_title, s.sort_artist FROM ({sql}) x JOIN tracks s ON s.id = x.id)"
        ending = where(list(filters)) + order(sort, then, reverse, "album, disc_no, track_no, sort_title")
        return self._tracks_from(sql, ending, *values)

    def _tracks_from(self, sql: str, ending: str, *values) -> list[dict]:
        rows = self.db.all(sql + ending, *values)
        for row in rows:
            row.pop("sort_title", None), row.pop("sort_artist", None)
        return rows

    def albums(self, sort="artist", then="year", reverse=False, filters=(), artist=None) -> list[dict]:
        allowed = {name: rule for name, rule in FILTERS.items() if name not in ("favourite", "suspicious", "info", "kept")}
        sql, values = f"SELECT * FROM ({ALBUMS % self._reachable()})", []
        sql += where(list(filters), allowed)
        if artist is not None:
            sql, values = f"SELECT * FROM ({sql}) WHERE artist = ?", [artist]
        rows = self.db.all(sql + order(sort, then, reverse, "sort_title"), *values)
        for row in rows:
            row["colors"] = json.loads(row["colors"]) if row["colors"] else None
            del row["sort_title"], row["sort_artist"]
        return rows

    def album(self, album: int) -> dict | None:
        found = next((a for a in self.albums() if a["id"] == album), None)
        return found and found | {"songs": self.tracks(album=album)}

    def artists(self) -> list[dict]:
        found: dict[str, dict] = {}
        for album in self.albums("artist", "year"):
            one = found.setdefault(
                plain(album["artist"]),
                {"name": album["artist"], "albums": 0, "tracks": 0, "plays": 0, "cover": None},
            )
            one["albums"] += 1
            one["tracks"] += album["tracks"]
            one["plays"] += album["plays"]
            one["cover"] = album["cover"] or one["cover"]
        return list(found.values())

    def folder(self, source: int, path: str) -> dict:
        """One level of a source, as it is on the disk."""
        prefix = path.strip("\\") + "\\" if path.strip("\\") else ""
        folders, ids = {}, []
        for row in self.db.all(
            "SELECT path, track_id FROM files WHERE source_id = ? AND substr(path, 1, ?) = ?"
            " ORDER BY path COLLATE NOCASE", source, len(prefix), prefix,
        ):
            first, inside, _ = row["path"][len(prefix):].partition("\\")
            if inside:
                folders[first] = folders.get(first, 0) + 1
            else:
                ids.append(row["track_id"])
        return {
            "folders": [{"name": name, "tracks": count} for name, count in folders.items()],
            "songs": self.tracks(ids=ids),
        }

    def search(self, text: str) -> dict:
        words = plain(text).split()
        if not words:
            return {"albums": [], "songs": []}
        rule = " AND ".join("instr(search, ?)" for _ in words)
        # Titles that start with the search come first.
        ids = [row["id"] for row in self.db.all(
            f"SELECT id FROM tracks WHERE {rule} AND id IN (SELECT track_id FROM files)"
            " ORDER BY instr(sort_title, ?) != 1, instr(sort_title, ?) = 0, sort_artist LIMIT 60",
            *words, " ".join(words), words[0],
        )]
        albums = [a for a in self.albums() if all(w in plain(f"{a['title']} {a['artist']}") for w in words)]
        return {"albums": albums[:12], "songs": self.tracks(ids=ids)}

    def lobby(self) -> dict:
        albums = [a for a in self.albums("added", "")]
        played = sorted((a for a in albums if a["last_played"]), key=lambda a: -a["last_played"])
        month_ago = time.time() - 30 * 86400
        return {
            "continue": played[:12],
            "recent": albums[:18],
            "forgotten": sorted(
                (a for a in played if a["last_played"] < month_ago and a["plays"] >= a["tracks"]),
                key=lambda a: -a["plays"],
            )[:12],
            "unplayed": random.sample(fresh := [a for a in albums if not a["last_played"]], min(12, len(fresh))),
        }

    def colors(self, cover: str | None) -> list[str] | None:
        row = self.db.one("SELECT colors FROM covers WHERE hash = ?", cover)
        return json.loads(row["colors"]) if row else None

    # Files

    def files(self, track: int) -> list[Path]:
        """Copies that can be opened now: the one the user picked, then those on the PC because they are faster."""
        return [Path(copy["path"]) for copy in self.copies(track) if copy["available"]]

    def copies(self, track: int) -> list[dict]:
        """Every file of a song, the one that plays first."""
        roots = self.roots()
        rows = self.db.all(
            "SELECT f.id, f.source_id, s.path root, f.path, COALESCE(f.duration, t.duration) duration, f.size,"
            " f.codec, f.lossless, f.bitrate, f.sample_rate, f.bit_depth, f.verdict, s.external"
            " FROM files f JOIN sources s ON s.id = f.source_id JOIN tracks t ON t.id = f.track_id"
            " WHERE f.track_id = ? ORDER BY f.chosen DESC, s.external, f.lossless DESC, f.size DESC, f.id", track)
        for row in rows:
            row["available"] = row["source_id"] in roots
            row["path"] = str(Path(roots.get(row["source_id"], row.pop("root"))) / row["path"])
            row.pop("root", None)
        return rows

    def choose(self, track: int, file: int) -> None:
        """Play this copy from now on."""
        self.copy(track, file)
        self.db.run("UPDATE files SET chosen = (id = ?) WHERE track_id = ?", file, track)

    def copy(self, track: int, file: int) -> dict:
        found = next((copy for copy in self.copies(track) if copy["id"] == file), None)
        if not found:
            raise Refused("That file isn't in your library any more.")
        return found

    # Favourites, playlists and plays

    def favourite(self, track: int, on: bool) -> None:
        self.db.run("UPDATE tracks SET favourite_at = ? WHERE id = ?", time.time() if on else None, track)

    def playlists(self) -> list[dict]:
        return self.db.all(
            "SELECT p.id, p.name, COUNT(t.id) tracks, COALESCE(SUM(t.duration), 0) duration,"
            " MIN(COALESCE(t.cover, a.cover)) cover FROM playlists p LEFT JOIN playlist_tracks e"
            " ON e.playlist_id = p.id LEFT JOIN tracks t ON t.id = e.track_id"
            " LEFT JOIN albums a ON a.id = t.album_id GROUP BY p.id ORDER BY p.name COLLATE NOCASE"
        )

    def create_playlist(self, name: str) -> int:
        if not name.strip():
            raise Refused("Give the playlist a name.")
        return self.db.run("INSERT INTO playlists (name, created_at) VALUES (?, ?)", name.strip(), time.time())

    def add_to_playlist(self, playlist: int, tracks: list[int]) -> None:
        with self.db.transaction():
            last = self.db.one(
                "SELECT COALESCE(MAX(position), 0) n FROM playlist_tracks WHERE playlist_id = ?", playlist
            )["n"]
            for number, track in enumerate(tracks, last + 1):
                self.db.run(
                    "INSERT INTO playlist_tracks (playlist_id, track_id, position) VALUES (?, ?, ?)",
                    playlist, track, number,
                )

    def remove_from_playlist(self, playlist: int, entry: int) -> None:
        self.db.run("DELETE FROM playlist_tracks WHERE playlist_id = ? AND id = ?", playlist, entry)

    def delete_playlist(self, playlist: int) -> None:
        self.db.run("DELETE FROM playlists WHERE id = ?", playlist)

    def start_play(self, track: int, duration: float, origin: str) -> int:
        return self.db.run(
            "INSERT INTO plays (track_id, started_at, duration, result, origin)"
            " VALUES (?, ?, ?, 'playing', ?)", track, time.time(), duration, origin,
        )

    def end_play(self, play: int, seconds: float, result: str) -> None:
        self.db.run("UPDATE plays SET seconds = ?, result = ? WHERE id = ?", round(seconds, 1), result, play)

    def stats(self, days: int | None = None) -> dict:
        since = time.time() - days * 86400 if days else 0
        db, plays = self.db, f"plays p JOIN tracks t ON t.id = p.track_id WHERE started_at > ?"
        return {
            "total": db.one(
                f"SELECT COALESCE(SUM({COUNTED.replace('duration', 'p.duration')}), 0) plays,"
                f" COALESCE(SUM(seconds), 0) seconds, COUNT(DISTINCT t.artist) artists,"
                f" SUM(result = 'skipped') skips FROM {plays}", since),
            "artists": db.all(
                f"SELECT t.artist name, SUM(seconds) seconds FROM {plays} GROUP BY t.artist"
                " HAVING SUM(seconds) > 0 ORDER BY 2 DESC LIMIT 10", since),
            "songs": db.all(
                f"SELECT t.id, t.title name, t.artist, SUM(seconds) seconds FROM {plays}"
                " GROUP BY t.id HAVING SUM(seconds) > 0 ORDER BY 4 DESC LIMIT 10", since),
            "days": db.all(
                f"SELECT date(started_at, 'unixepoch', 'localtime') day, SUM(seconds) seconds"
                f" FROM {plays} GROUP BY 1 ORDER BY 1", since),
        }
