"""Lyrics: from the song's own files, or from lrclib.net if the user allows it."""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from vinylocity import tags
from vinylocity.library import Library

ONLINE = "https://lrclib.net/api/get"
TRY_AGAIN = 7 * 86400  # after finding nothing online
STAMP = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def parse(text: str) -> dict:
    """{"synced", "lines": [{"at", "text"}]}. "at" is None for lyrics without times."""
    timed, loose, shift = [], [], 0.0
    for line in text.splitlines():
        if found := re.fullmatch(r"\s*\[offset:\s*([+-]?\d+)\s*\]\s*", line, re.I):
            shift = int(found[1]) / 1000
            continue
        stamps = STAMP.findall(line)
        words = re.sub(r"<\d+:\d+(?:\.\d+)?>", "", STAMP.sub("", line)).strip()
        for minutes, seconds, part in stamps:
            timed.append((int(minutes) * 60 + int(seconds) + (float(f"0.{part}") if part else 0), words))
        if not stamps and not re.fullmatch(r"\s*\[[a-z]+:.*\]\s*", line, re.I):
            loose.append(words)
    if timed:
        timed.sort(key=lambda item: item[0])
        return {"synced": True, "lines": [{"at": max(0.0, at - shift), "text": words} for at, words in timed]}
    text = "\n".join(loose).strip()
    return {"synced": False, "lines": [{"at": None, "text": line} for line in text.split("\n")] if text else []}


def ask_online(track: dict) -> str:
    query = {"artist_name": track["artist"], "track_name": track["title"],
             "album_name": track["album"] or "", "duration": round(track["duration"])}
    request = urllib.request.Request(
        f"{ONLINE}?{urllib.parse.urlencode(query)}", headers={"User-Agent": "Vinylocity/0.1"}
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as answer:
            found = json.load(answer)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return ""
        raise
    return found.get("syncedLyrics") or found.get("plainLyrics") or ""


def find(library: Library, track: int, online: bool, log) -> dict:
    for file in library.files(track)[:1]:
        try:
            if text := tags.lyrics(file):
                if (found := parse(text))["lines"]:
                    return found | {"origin": "file"}
        except Exception as error:
            log.warning("lyrics.unreadable", file=str(file), exc=error)
    saved = library.db.one("SELECT text, fetched_at FROM lyrics WHERE track_id = ?", track)
    if online and (not saved or not saved["text"] and saved["fetched_at"] < time.time() - TRY_AGAIN):
        rows = library.tracks(ids=[track])
        if rows:
            try:
                with log.span("lyrics.online", track=track) as result:
                    text = ask_online(rows[0])
                    result["found"] = bool(text)
            except (OSError, ValueError):  # offline; the span has logged it
                return {"synced": False, "lines": [], "origin": "offline"}
            saved = {"text": text}
            library.db.run("INSERT OR REPLACE INTO lyrics VALUES (?, ?, ?)", track, text, time.time())
    if saved and saved["text"]:
        return parse(saved["text"]) | {"origin": "lrclib.net"}
    return {"synced": False, "lines": [], "origin": None}
