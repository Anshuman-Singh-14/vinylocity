"""The database. One connection, shared by all threads, behind one lock."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

SCHEMA = """
CREATE TABLE sources (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL,                 -- as it was when added; the drive letter may change
    serial INTEGER NOT NULL DEFAULT 0,  -- recognises the drive under another letter
    external INTEGER NOT NULL DEFAULT 0,
    home INTEGER NOT NULL DEFAULT 0     -- where copies and downloads go
);
CREATE TABLE albums (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL, artist TEXT NOT NULL,
    sort_title TEXT NOT NULL, sort_artist TEXT NOT NULL,
    year INTEGER, genre TEXT, cover TEXT,
    added_at REAL NOT NULL
);
-- A track is the music. Its files are the copies of it. A track without files is hidden but
-- kept, so its plays and playlists are still there if the file comes back.
CREATE TABLE tracks (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    album_id INTEGER REFERENCES albums(id),
    title TEXT NOT NULL, artist TEXT NOT NULL,
    sort_title TEXT NOT NULL, sort_artist TEXT NOT NULL, search TEXT NOT NULL,
    track_no INTEGER, disc_no INTEGER, year INTEGER, genre TEXT,
    duration REAL NOT NULL DEFAULT 0, cover TEXT,
    favourite_at REAL, added_at REAL NOT NULL
);
CREATE INDEX tracks_album ON tracks(album_id);
CREATE TABLE files (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    path TEXT NOT NULL,                 -- inside the source
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    size INTEGER NOT NULL, mtime REAL NOT NULL,
    codec TEXT, lossless INTEGER NOT NULL DEFAULT 0,
    bitrate INTEGER, sample_rate INTEGER, bit_depth INTEGER,
    UNIQUE (source_id, path)
);
CREATE INDEX files_track ON files(track_id);
CREATE TABLE covers (hash TEXT PRIMARY KEY, colors TEXT NOT NULL);
CREATE TABLE plays (
    id INTEGER PRIMARY KEY,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    started_at REAL NOT NULL,
    seconds REAL NOT NULL DEFAULT 0,    -- really listened, without pauses
    duration REAL NOT NULL DEFAULT 0,
    result TEXT NOT NULL,               -- playing, finished, skipped, stopped or error
    origin TEXT NOT NULL DEFAULT ''     -- where it was started from, such as "album:12"
);
CREATE INDEX plays_track ON plays(track_id, started_at);
CREATE TABLE playlists (id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE playlist_tracks (
    id INTEGER PRIMARY KEY,
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    position INTEGER NOT NULL
);
CREATE TABLE lyrics (track_id INTEGER PRIMARY KEY REFERENCES tracks(id), text TEXT NOT NULL,
    fetched_at REAL NOT NULL);
"""
EXTRAS = """
ALTER TABLE sources ADD COLUMN mode TEXT NOT NULL DEFAULT 'leave';  -- or 'organised'
ALTER TABLE files ADD COLUMN verdict TEXT;       -- after a check: fine, suspicious, upsampled or unknown
ALTER TABLE files ADD COLUMN cutoff REAL;        -- where a suspicious file's sound stops, in Hz
ALTER TABLE files ADD COLUMN kept INTEGER NOT NULL DEFAULT 0;        -- copied from an external drive
ALTER TABLE files ADD COLUMN needs_info INTEGER NOT NULL DEFAULT 0;  -- no title or album in the file
-- Changes to tags that stay in the app, for files that weren't or couldn't be changed.
CREATE TABLE edits (source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    path TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (source_id, path));
CREATE TABLE moves (id INTEGER PRIMARY KEY, batch INTEGER NOT NULL, at REAL NOT NULL,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    old TEXT NOT NULL, new TEXT NOT NULL);
CREATE TABLE sounds (track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    vector BLOB NOT NULL, tempo REAL, energy REAL);
CREATE TABLE blocked (track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE, at REAL NOT NULL);
CREATE TABLE artist_info (key TEXT PRIMARY KEY, name TEXT NOT NULL, mbid TEXT, albums TEXT NOT NULL,
    similar TEXT NOT NULL, fetched_at REAL NOT NULL);
CREATE TABLE smart (id INTEGER PRIMARY KEY, name TEXT NOT NULL, rules TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE downloads (id INTEGER PRIMARY KEY, username TEXT NOT NULL, folder TEXT NOT NULL,
    files TEXT NOT NULL, state TEXT NOT NULL, message TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);
"""
# Files that share a track are read again, because different recordings used to be put together.
LENGTHS = """
ALTER TABLE files ADD COLUMN duration REAL;
ALTER TABLE files ADD COLUMN chosen INTEGER NOT NULL DEFAULT 0; -- the user picked this copy to play
UPDATE files SET mtime = 0 WHERE track_id IN (SELECT track_id FROM files GROUP BY track_id HAVING COUNT(*) > 1);
"""
MIGRATIONS = [SCHEMA, EXTRAS, LENGTHS]  # add to the end; never change one that was released


class Database:
    migrations = MIGRATIONS

    def __init__(self, path: Path | str) -> None:
        self._lock = RLock()
        self._depth = 0
        self._con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._con.row_factory = sqlite3.Row
        for setting in ("journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"):
            self._con.execute(f"PRAGMA {setting}")
        done = self._con.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(self.migrations[done:], done + 1):
            self._con.executescript(f"BEGIN; {script}; PRAGMA user_version={number}; COMMIT;")

    def all(self, sql: str, *values) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._con.execute(sql, values)]

    def one(self, sql: str, *values) -> dict | None:
        with self._lock:
            row = self._con.execute(sql, values).fetchone()
            return dict(row) if row else None

    def run(self, sql: str, *values) -> int:
        """Run a change. Gives the id of a new row."""
        with self._lock:
            return self._con.execute(sql, values).lastrowid

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All or nothing. One inside another joins it."""
        with self._lock:
            if not self._depth:
                self._con.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if not self._depth:
                    self._con.execute("ROLLBACK")
                raise
            self._depth -= 1
            if not self._depth:
                self._con.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self._con.close()
