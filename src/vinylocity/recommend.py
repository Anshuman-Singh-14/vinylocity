"""Suggests music. Your own behaviour, how songs sound, and genre and artist, in one score.

Everything here works offline. Only "New to you" uses the network, and only if that is turned on.
"""

import datetime
import json
import random
import time
from collections import Counter, defaultdict

import numpy as np

from vinylocity.library import Library, Refused, main_artist, plain

SONGS = 25  # in a mix


class Recommender:
    def __init__(self, library: Library, settings) -> None:
        self._library, self._settings = library, settings
        self._cache: tuple | None = None

    def _sounds(self) -> tuple[dict[int, int], np.ndarray]:
        """Where each song is in the table, and the table, with every column on the same scale."""
        mark = self._library.db.one("SELECT COUNT(*) n, MAX(rowid) m FROM sounds")
        mark = (mark["n"], mark["m"])
        if not self._cache or self._cache[0] != mark:
            rows = self._library.db.all("SELECT track_id, vector FROM sounds")
            table = np.stack([np.frombuffer(r["vector"], "float32") for r in rows]) if rows else np.zeros((0, 1), "float32")
            if len(table):
                table = (table - table.mean(0)) / (table.std(0) + 1e-6)
                table = np.clip(table, -3, 3)
                table /= np.linalg.norm(table, axis=1, keepdims=True) + 1e-9
            self._cache = (mark, {r["track_id"]: i for i, r in enumerate(rows)}, table)
        return self._cache[1], self._cache[2]

    def _taste(self) -> dict[int, float]:
        """How much each song is liked, from what was done with it. Old plays count less."""
        now, taste = time.time(), defaultdict(float)
        for play in self._library.db.all("SELECT track_id, started_at, seconds, duration, result FROM plays WHERE result != 'error'"):
            heard = min(1.0, play["seconds"] / play["duration"]) if play["duration"] else 0
            age = 0.5 ** ((now - play["started_at"]) / (120 * 86400))
            if heard >= 0.5:
                taste[play["track_id"]] += heard * age
            elif play["result"] == "skipped" and 1 < play["seconds"] < 45:
                taste[play["track_id"]] -= 0.6 * age
        for row in self._library.db.all("SELECT id FROM tracks WHERE favourite_at IS NOT NULL"):
            taste[row["id"]] += 2
        for row in self._library.db.all("SELECT DISTINCT track_id id FROM playlist_tracks"):
            taste[row["id"]] += 0.7
        return taste

    def _songs(self) -> list[dict]:
        blocked = {r["track_id"] for r in self._library.db.all("SELECT track_id FROM blocked")}
        return [t for t in self._library.tracks() if t["available"] and t["id"] not in blocked]

    def like(self, seeds: list[int], count: int = SONGS, skip: set[int] = frozenset(), dice: random.Random | None = None) -> list[dict]:
        """Songs that go well with these, best first, each with a "reason"."""
        dice, songs, taste = dice or random.Random(), self._songs(), self._taste()
        about = {t["id"]: t for t in self._library.tracks(ids=list(dict.fromkeys(seeds)))}
        if not about or not songs:
            return []
        places, table = self._sounds()
        known = [places[s] for s in about if s in places]
        middle = table[known].mean(0) if known else None
        if middle is not None:
            middle = middle / (np.linalg.norm(middle) + 1e-9)
        genres = Counter(t["genre"] for t in about.values() if t["genre"])
        artists = {plain(main_artist(t["artist"])) for t in about.values()}
        brave = self._settings["adventure"] / 100
        by_artist = defaultdict(list)
        for song in songs:
            by_artist[plain(main_artist(song["artist"]))].append(taste.get(song["id"], 0))
        fond = {name: float(np.tanh(sum(v) / 4)) for name, v in by_artist.items()}
        found, now = [], time.time()
        for song in songs:
            if song["id"] in about or song["id"] in skip:
                continue
            artist = plain(main_artist(song["artist"]))
            sound = float(table[places[song["id"]]] @ middle) if middle is not None and song["id"] in places else None
            genre = genres.get(song["genre"], 0) / max(1, len(about)) if song["genre"] else 0
            own = float(np.tanh(taste.get(song["id"], 0) / 2))
            parts = {
                "sound": 1.1 * (sound if sound is not None else 0.1),
                "genre": 0.45 * genre,
                "artist": (0.45 - 0.6 * brave) * (artist in artists),
                "own": (0.7 - 0.6 * brave) * own + (0.25 if own < 0 else 0) * own,
                "fond": (0.3 - 0.3 * brave) * fond[artist],
                "new": 0.4 * brave * (song["plays"] == 0),
            }
            tired = 0.8 * 0.5 ** ((now - song["last_played"]) / (2 * 86400)) if song["last_played"] else 0
            found.append((sum(parts.values()) - tired + dice.uniform(0, 0.1 + 0.25 * brave), parts, song))
        found.sort(key=lambda item: -item[0])
        chosen, per_artist = [], Counter()
        most = max(2, count // 6) if len(by_artist) > 6 else count
        for _, parts, song in found:
            if per_artist[song["artist"]] >= most:
                continue
            per_artist[song["artist"]] += 1
            chosen.append(song | {"reason": self._reason(parts, song, about)})
            if len(chosen) == count:
                break
        return chosen

    @staticmethod
    def _reason(parts: dict, song: dict, about: dict) -> str:
        name = next(iter(about.values()))["title"] if len(about) == 1 else "what you've been playing"
        best = max(parts, key=parts.get)
        if best == "own" and song["favourite"]:
            return "One of your favourites"
        if best == "own" and song["plays"]:
            return f"You've played it {song['plays']} time{'s' if song['plays'] != 1 else ''}"
        if best == "fond":
            return f"You like {song['artist']}"
        if best == "artist":
            return f"Also by {song['artist']}"
        if best == "genre":
            return f"More {song['genre']}"
        if best == "new":
            return "You haven't played it yet"
        return f"Sounds like {name}"

    def radio(self, track: int, count: int = 40) -> list[dict]:
        return self.like([track], count)

    def carry_on(self, track: int, skip: set[int]) -> list[int]:
        """For the player: what comes after the queue ends."""
        return [t["id"] for t in self.like([track], 1, skip)]

    def mixes(self) -> list[dict]:
        """A few mixes for today. They stay the same until tomorrow."""
        today = datetime.date.today().isoformat()
        taste, songs = self._taste(), {t["id"]: t for t in self._songs()}
        liked = sorted((i for i in taste if taste[i] > 0.3 and i in songs), key=lambda i: -taste[i])[:120]
        groups: dict[str, list[int]] = defaultdict(list)
        for song in liked:
            groups[songs[song]["genre"] or songs[song]["artist"]].append(song)
        mixes = []
        if liked:
            dice = random.Random(today + "all")
            found = self.like(dice.sample(liked[:30], min(6, len(liked))), dice=dice)
            mixes.append({"name": "Made for today", "songs": found})
        for name, seeds in sorted(groups.items(), key=lambda g: -len(g[1]))[:4]:
            dice = random.Random(today + name)
            found = self.like(dice.sample(seeds, min(5, len(seeds))), dice=dice)
            if len(found) >= 8:
                mixes.append({"name": f"{name} mix", "songs": found})
        unheard = [t for t in songs.values() if not t["plays"]]
        if len(unheard) >= 8:
            random.Random(today + "new").shuffle(unheard)
            mixes.append({"name": "Never played", "songs": [t | {"reason": "You haven't played it yet"} for t in unheard[:SONGS]]})
        return [m for m in mixes if m["songs"]]

    def block(self, track: int, on: bool) -> None:
        if on:
            self._library.db.run("INSERT OR REPLACE INTO blocked VALUES (?, ?)", track, time.time())
        else:
            self._library.db.run("DELETE FROM blocked WHERE track_id = ?", track)

    def new_artists(self, online) -> list[dict]:
        """Artists that aren't in the library, but are played by people who like the same ones."""
        taste, per_artist = self._taste(), Counter()
        for song in self._library.tracks():
            if song["artist"] not in ("Unknown artist", "Various Artists"):
                per_artist[song["album_artist"] or song["artist"]] += max(0, taste.get(song["id"], 0)) + 0.01
        have = {plain(a["name"]) for a in self._library.artists()} | {plain(main_artist(n)) for n in per_artist}
        points, because = Counter(), defaultdict(list)
        for name, weight in per_artist.most_common(6):
            similar = online.artist(name)["similar"]
            top = max((s["score"] for s in similar), default=1)
            for one in similar:
                if plain(one["name"]) not in have:
                    points[one["name"]] += one["score"] / top * min(weight, 10)
                    because[one["name"]].append(name)
        return [{"name": name, "because": because[name][:2]} for name, _ in points.most_common(24)]


# Smart playlists: rules instead of a fixed list

RULES = {
    "genre": str, "artist": str, "from_year": int, "to_year": int, "added_days": int, "min_plays": int,
    "max_plays": int, "unplayed_days": int, "favourite": bool, "lossless": bool, "limit": int, "sort": str,
}
ORDERS = {
    "random": lambda t: random.random(), "added": lambda t: -t["added_at"], "plays": lambda t: -t["plays"],
    "oldest": lambda t: t["last_played"] or 0,
}


def check_rules(rules: dict) -> dict:
    clean = {}
    for name, value in rules.items():
        if name not in RULES or value is None or value is False or value == "":
            continue
        try:
            clean[name] = RULES[name](value)
        except (TypeError, ValueError):
            raise Refused("One of the numbers isn't a number.") from None
    if clean.get("sort", "random") not in ORDERS:
        raise Refused("Unknown order.")
    if not set(clean) - {"sort", "limit"}:
        raise Refused("Choose at least one rule.")
    return clean


def smart_songs(library: Library, rules: dict) -> list[dict]:
    now, day = time.time(), 86400
    tests = {
        "genre": lambda t, v: plain(v) in plain(t["genre"] or ""),
        "artist": lambda t, v: plain(v) in plain(f"{t['artist']} {t['album_artist'] or ''}"),
        "from_year": lambda t, v: (t["year"] or 0) >= v,
        "to_year": lambda t, v: 0 < (t["year"] or 0) <= v,
        "added_days": lambda t, v: t["added_at"] > now - v * day,
        "min_plays": lambda t, v: t["plays"] >= v,
        "max_plays": lambda t, v: t["plays"] <= v,
        "unplayed_days": lambda t, v: not t["last_played"] or t["last_played"] < now - v * day,
        "favourite": lambda t, v: t["favourite"], "lossless": lambda t, v: t["lossless"],
    }
    songs = [t for t in library.tracks() if all(tests[n](t, v) for n, v in rules.items() if n in tests)]
    songs.sort(key=ORDERS[rules.get("sort", "random")])
    return songs[: rules.get("limit", 100)]


class Smart:
    def __init__(self, library: Library) -> None:
        self._library = library

    def all(self) -> list[dict]:
        rows = self._library.db.all("SELECT id, name, rules FROM smart ORDER BY name COLLATE NOCASE")
        return [row | {"rules": json.loads(row["rules"])} for row in rows]

    def save(self, name: str, rules: dict, number: int | None = None) -> int:
        if not name.strip():
            raise Refused("Give the playlist a name.")
        text = json.dumps(check_rules(rules))
        if number:
            self._library.db.run("UPDATE smart SET name = ?, rules = ? WHERE id = ?", name.strip(), text, number)
            return number
        return self._library.db.run("INSERT INTO smart (name, rules, created_at) VALUES (?, ?, ?)", name.strip(), text, time.time())

    def delete(self, number: int) -> None:
        self._library.db.run("DELETE FROM smart WHERE id = ?", number)

    def songs(self, number: int) -> list[dict]:
        row = next((s for s in self.all() if s["id"] == number), None)
        return smart_songs(self._library, row["rules"]) if row else []
