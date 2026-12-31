"""What could be better in the library."""

from pathlib import Path

from vinylocity.library import Library, plain
from vinylocity.online import loose


def report(library: Library) -> dict:
    db, albums = library.db, library.albums()
    suspicious = db.all(
        "SELECT t.id, t.title, t.artist, a.title album, t.album_id, f.verdict, f.cutoff, f.path FROM files f"
        " JOIN tracks t ON t.id = f.track_id LEFT JOIN albums a ON a.id = t.album_id"
        " WHERE f.verdict IN ('suspicious', 'upsampled') ORDER BY t.sort_artist, album, t.track_no")
    checked = db.one("SELECT COUNT(*) total, COUNT(verdict) done FROM files WHERE lossless")
    twice = db.all(
        "SELECT a.id, a.title, a.artist, COUNT(DISTINCT t.id) tracks, SUM(f.size) - SUM(b.best) extra FROM albums a"
        " JOIN tracks t ON t.album_id = a.id JOIN files f ON f.track_id = t.id"
        " JOIN (SELECT track_id, MAX(id) one, MAX(size) best FROM files GROUP BY track_id HAVING COUNT(*) > 1) b"
        " ON b.track_id = t.id GROUP BY a.id HAVING COUNT(f.id) > COUNT(DISTINCT t.id) ORDER BY a.sort_artist")
    for album in twice:
        rows = db.all("SELECT f.size, f.track_id FROM files f JOIN tracks t ON t.id = f.track_id WHERE t.album_id = ?", album["id"])
        sizes: dict[int, list[int]] = {}
        for row in rows:
            sizes.setdefault(row["track_id"], []).append(row["size"])
        album["extra"] = sum(sum(s) - max(s) for s in sizes.values())
    groups: dict[tuple, list[dict]] = {}
    for album in albums:
        groups.setdefault((plain(album["artist"]), loose(album["title"])), []).append(album)
    lossless = {key for key, group in groups.items() if any(a["lossless"] for a in group)}
    return {
        "checked": checked,
        "suspicious": [s | {"file": Path(s.pop("path")).name} for s in suspicious],
        "twice": twice,
        "editions": [group for group in groups.values() if len(group) > 1],
        "upgrades": [a for key, group in groups.items() if key not in lossless for a in group],
        "info": library.tracks(filters=["info"]),
    }
