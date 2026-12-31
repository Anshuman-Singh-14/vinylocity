"""Asks MusicBrainz, the Cover Art Archive and ListenBrainz. Only runs if the user turned it on."""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from threading import Lock

from vinylocity import VERSION
from vinylocity.library import Library, Refused, plain

AGENT = {"User-Agent": f"Vinylocity/{VERSION}", "Accept": "application/json"}
MUSICBRAINZ = "https://musicbrainz.org/ws/2/"
COVERS = "https://coverartarchive.org/release/"
SIMILAR = "https://labs.api.listenbrainz.org/similar-artists/json"
ALGORITHM = "session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30"
FRESH = 14 * 86400
EXTRA = re.compile(r"[(\[][^)\]]*\b(deluxe|remaster(ed)?|edition|version|anniversary|expanded|bonus|explicit|mono|stereo|reissue)\b[^)\]]*[)\]]", re.I)


def loose(title: str) -> str:
    """The same for "OK Computer" and "OK Computer (Deluxe Edition)"."""
    title = EXTRA.sub("", title)
    title = re.sub(r"\s+-\s+[^-]*\b(remaster(ed)?|deluxe|edition)\b.*$", "", title, flags=re.I)
    return re.sub(r"[^\w]+", "", plain(title)) or plain(title)


def quoted(text: str) -> str:
    return '"' + text.replace("\\", " ").replace('"', " ") + '"'


class Online:
    def __init__(self, library: Library, settings, log) -> None:
        self._library, self._settings, self._log = library, settings, log
        self._turn, self._next = Lock(), 0.0

    def _fetch(self, url: str, limit: int = 8_000_000) -> bytes:
        if not self._settings["online_info"]:
            raise Refused("Turn on online music info first, in Settings.")
        host = urllib.parse.urlsplit(url).hostname
        try:
            with self._log.span("online", "info", host=host):
                with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=12) as answer:
                    return answer.read(limit)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return b""
            raise Refused(f"{host} is busy. Try again in a minute.") from None
        except OSError:
            raise Refused(f"{host} can't be reached now.") from None

    def _musicbrainz(self, what: str, **query) -> dict:
        with self._turn:  # they allow one question a second
            time.sleep(max(0.0, self._next - time.monotonic()))
            try:
                return json.loads(self._fetch(f"{MUSICBRAINZ}{what}?{urllib.parse.urlencode(query | {'fmt': 'json'})}") or b"{}")
            finally:
                self._next = time.monotonic() + 1.1

    # Artists

    def artist(self, name: str) -> dict:
        """{"albums", "similar"} for an artist. Remembered for two weeks."""
        key = plain(name)
        saved = self._library.db.one("SELECT * FROM artist_info WHERE key = ?", key)
        if not saved or saved["fetched_at"] < time.time() - FRESH:
            found = self._musicbrainz("artist", query=f"artist:{quoted(name)}", limit=5).get("artists", [])
            match = next((a for a in found if plain(a["name"]) == key), None)
            if match is None and found and int(found[0].get("score", 0)) >= 95:
                match = found[0]
            albums, similar = [], []
            if match:
                offset = 0
                while offset < 500:
                    page = self._musicbrainz("release-group", artist=match["id"], type="album", limit=100, offset=offset)
                    groups = page.get("release-groups", [])
                    albums += [
                        {"title": g["title"], "year": int(g["first-release-date"][:4]) if g.get("first-release-date") else None}
                        for g in groups if g.get("primary-type") == "Album" and not g.get("secondary-types")
                    ]
                    offset += 100
                    if offset >= page.get("release-group-count", 0):
                        break
                query = urllib.parse.urlencode({"artist_mbids": match["id"], "algorithm": ALGORITHM})
                try:
                    similar = [{"name": a["name"], "score": a["score"]} for a in json.loads(self._fetch(f"{SIMILAR}?{query}") or b"[]")][:40]
                except (Refused, ValueError, KeyError):
                    self._log.info("similar.unavailable", artist=name)
            self._library.db.run(
                "INSERT OR REPLACE INTO artist_info VALUES (?, ?, ?, ?, ?, ?)", key, name,
                match["id"] if match else None, json.dumps(albums), json.dumps(similar), time.time())
            saved = {"albums": json.dumps(albums), "similar": json.dumps(similar), "mbid": match and match["id"]}
        return {"known": bool(saved["mbid"]), "albums": json.loads(saved["albums"]), "similar": json.loads(saved["similar"])}

    def missing(self, name: str) -> dict:
        """Studio albums of an artist that aren't in the library."""
        info = self.artist(name)
        have = {loose(a["title"]) for a in self._library.albums() if plain(a["artist"]) == plain(name)}
        gaps = {loose(a["title"]): a for a in info["albums"] if loose(a["title"]) not in have}
        return {"known": info["known"], "missing": sorted(gaps.values(), key=lambda a: a["year"] or 9999)}

    # Looking up the tags of one album

    def releases(self, artist: str, album: str) -> list[dict]:
        query = f"release:{quoted(album)}" + (f" AND artist:{quoted(artist)}" if artist and artist != "Unknown artist" else "")
        return [
            {"id": r["id"], "title": r["title"], "artist": "".join(c["name"] + c.get("joinphrase", "") for c in r.get("artist-credit", [])),
             "year": (r.get("date") or "")[:4], "tracks": r.get("track-count"), "country": r.get("country"),
             "format": ", ".join(m["format"] for m in r.get("media", []) if m.get("format"))}
            for r in self._musicbrainz("release", query=query, limit=12).get("releases", [])
        ]

    def release(self, release: str) -> dict:
        if not re.fullmatch(r"[0-9a-f-]{36}", release):
            raise Refused("Unknown album.")
        found = self._musicbrainz(f"release/{release}", inc="recordings+artist-credits+release-groups")
        if not found.get("media"):
            raise Refused("MusicBrainz doesn't have that album any more.")
        credit = lambda item: "".join(c["name"] + c.get("joinphrase", "") for c in item.get("artist-credit", []))
        first = found.get("release-group", {}).get("first-release-date") or found.get("date") or ""
        return {
            "album": found["title"], "album_artist": credit(found), "year": first[:4],
            "tracks": [
                {"disc_no": medium["position"], "track_no": track["position"], "title": track["title"], "artist": credit(track) or credit(found)}
                for medium in found["media"] for track in medium.get("tracks", [])
            ],
        }

    def cover(self, release: str) -> bytes:
        if not re.fullmatch(r"[0-9a-f-]{36}", release):
            raise Refused("Unknown album.")
        return self._fetch(f"{COVERS}{release}/front-1200", 15_000_000)
