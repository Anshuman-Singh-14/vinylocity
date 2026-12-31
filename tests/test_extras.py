import base64
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile
from conftest import album, picture, song, wait_for
from mutagen.flac import FLAC
from test_app import app, client  # noqa: F401  (fixtures)

from vinylocity import organise, secrets, sound, soulseek, tags
from vinylocity.library import Refused
from vinylocity.online import loose
from vinylocity.organise import place


def source(client, app, folder):
    assert client.post("/api/sources", json={"path": str(folder)}).status_code == 200
    number = client.get("/api/state").json()["sources"][-1]["id"]
    number = next(s["id"] for s in client.get("/api/state").json()["sources"] if s["path"] == str(folder))
    wait_for(lambda: app.scanner._jobs.empty() and not app.scanner.working.locked())
    app.scanner.scan(number)
    return number


# Tidying

def test_places():
    track = {"title": "So/What?", "artist": "Miles", "album_artist": "", "album": "Blue", "track_no": 1, "disc_no": 2, "year": None, "genre": None}
    assert place(track, ".flac").as_posix() == "Miles/Blue/2-01 - So_What_.flac"
    assert place(track | {"album": None, "track_no": None}, ".mp3").as_posix() == "Miles/Singles/So_What_.mp3"
    assert place(track | {"year": 1959, "disc_no": 1}, ".flac", "{genre}/{artist} ({year})/{track}. {title}").as_posix() == "Miles (1959)/01. So_What_.flac"
    assert ".." not in place(track | {"title": "..", "album": "../.."}, ".flac").parts


def test_tidy_preview_changes_nothing_and_undo_puts_everything_back(client, app, music):
    songs = [song(music / "mess" / f"x{n}.flac", title=f"T{n}", artist="Nova", album="Far", tracknumber=n, date=1999) for n in (1, 2)]
    twin = song(music / "other" / "again.flac", title="T1", artist="Nova", album="Far", tracknumber=1, date=1999)
    unknown = song(music / "raw idea.flac")
    (music / "mess" / "front.jpg").write_bytes(picture("blue"))
    songs[0].with_suffix(".lrc").write_text("[00:01.00]hi")
    before = {p.relative_to(music): p.read_bytes() for p in music.rglob("*") if p.is_file()}
    number = source(client, app, music)
    plan = client.get(f"/api/sources/{number}/tidy").json()
    assert plan["count"] == 3 and all(p.exists() for p in songs)
    ids = {t["id"] for t in client.get("/api/tracks").json()}
    assert client.post(f"/api/sources/{number}/mode", json={"mode": "organised"}).json() == {"moved": 3, "failed": []}
    folder = music / "Nova" / "1999 - Far"
    assert {p.name for p in folder.iterdir()} == {"01 - T1.flac", "01 - T1 (2).flac", "02 - T2.flac", "01 - T1.lrc", "front.jpg"}
    assert not (music / "mess").exists() and not (music / "other").exists() and unknown.exists()
    assert app.scanner.scan(number)["new"] == 0 and {t["id"] for t in client.get("/api/tracks").json()} == ids
    assert client.get(f"/api/sources/{number}/tidy").json()["count"] == 0
    assert client.post("/api/tidy/undo").json()["moved"] == 3 and twin.exists()
    after = {p.relative_to(music): p.read_bytes() for p in music.rglob("*") if p.is_file()}
    assert {k: v for k, v in after.items() if k.suffix == ".flac"} == {k: v for k, v in before.items() if k.suffix == ".flac"}
    assert client.post("/api/tidy/undo").status_code == 400


def test_organised_folders_stay_tidy(client, app, music):
    number = source(client, app, music)
    client.post(f"/api/sources/{number}/mode", json={"mode": "organised"})
    song(music / "new.flac", title="Late", artist="Nova", album="Far", tracknumber=9, date=1999)
    wait_for(lambda: (music / "Nova" / "1999 - Far" / "09 - Late.flac").exists(), 12)


def test_merging_copies_checks_and_only_then_recycles(client, app, music, tmp_path, monkeypatch):
    away = tmp_path / "away"
    files = album(away, "Nova", "Far", seconds=1)
    album(music, "Nova", "Far", count=1, seconds=1)  # one of them is home already
    shutil.copy(files[0], music / "Nova" / "Far" / "01.flac")
    source(client, app, music)
    second = source(client, app, away)
    binned = []
    monkeypatch.setattr(organise, "recycle", lambda path: (binned.append(path), path.unlink()))
    plan = client.post("/api/merge/preview", json={"sources": [second]}).json()
    assert (plan["copy"], plan["already"], plan["originals"]) == (2, 1, 1)
    assert client.post("/api/merge", json={"sources": [second]}).json() == {"songs": 2}
    wait_for(lambda: client.post("/api/merge/preview", json={"sources": [second]}).json()["originals"] == 3)
    assert all(f.exists() for f in files) and not binned
    assert client.post("/api/merge/recycle", json={"sources": [second]}).json() == {"recycled": 3, "failed": 0}
    assert len(client.get("/api/tracks").json()) == 3 and len(list(music.rglob("*.flac"))) == 3


def test_a_worse_copy_at_home_does_not_count(client, app, music, tmp_path):
    [file] = album(tmp_path / "away", count=1, seconds=2)
    source(client, app, music)
    second = source(client, app, tmp_path / "away")
    client.post("/api/merge", json={"sources": [second]})
    wait_for(lambda: list(music.rglob("*.flac")))
    wait_for(lambda: client.post("/api/merge/preview", json={"sources": [second]}).json()["originals"] == 1)
    app.library.db.run("UPDATE files SET lossless = 0, bitrate = 100 WHERE source_id != ?", second)
    assert client.post("/api/merge/preview", json={"sources": [second]}).json()["originals"] == 0


def test_no_recycle_bin_means_no_deleting(tmp_path, monkeypatch):
    file = tmp_path / "x.flac"
    file.write_bytes(b"x")
    monkeypatch.setattr(organise.drives, "kernel32", type("K", (), {"GetDriveTypeW": staticmethod(lambda root: 2)}))
    with pytest.raises(Refused):
        organise.recycle(file)
    assert file.exists()


# Editing

@pytest.mark.parametrize("kind", ["flac", "mp3", "ogg", "wav", "aiff"])
def test_tags_are_written_and_the_sound_stays(tmp_path, kind):
    wave = np.sin(np.arange(44100) / 20).astype("float32") * 0.2
    file = tmp_path / f"a.{kind}"
    soundfile.write(file, wave, 44100)
    before, _ = soundfile.read(file)
    tags.write(file, {"title": "Ünï", "artist": "Me", "album": "B", "album_artist": "Us", "track_no": 4, "disc_no": 2, "year": 1987, "genre": "Jazz"}, picture("red"))
    found = tags.read(str(file), str(tmp_path))
    assert (found["title"], found["artist"], found["album"], found["album_artist"], found["track_no"], found["disc_no"], found["year"], found["genre"]) == ("Ünï", "Me", "B", "Us", 4, 2, 1987, "Jazz")
    assert found["cover"] and not found["needs_info"]
    after, _ = soundfile.read(file)
    assert np.array_equal(before, after)
    tags.write(file, {"genre": None})
    assert tags.read(str(file), str(tmp_path))["genre"] is None and not list(tmp_path.glob("*.editing*"))


def test_edit_in_the_app_leaves_files_alone_and_lasts(client, app, music):
    [file] = album(music, count=1)
    before = file.read_bytes()
    number = source(client, app, music)
    [track] = client.get("/api/tracks").json()
    body = {"tracks": [track["id"]], "changes": {"title": "Mine", "year": "2020"}, "cover": base64.b64encode(picture("green")).decode()}
    assert client.post("/api/edit", json=body).json() == {"failed": []}
    file.touch()
    app.scanner.scan(number)
    [now] = client.get("/api/tracks").json()
    assert (now["id"], now["title"], now["year"]) == (track["id"], "Mine", 2020) and now["cover"] != track["cover"]
    assert file.read_bytes() == before
    client.post("/api/edit", json=body | {"changes": {"title": "In file"}, "in_files": True})
    assert FLAC(file)["title"] == ["In file"]
    for bad in ({"title": ""}, {"year": "soon"}, {"path": "x"}):
        assert client.post("/api/edit", json={"tracks": [track["id"]], "changes": bad}).status_code == 400


def test_lookup_fills_in_an_album(client, app, music, monkeypatch):
    album(music, "nova", "far")
    source(client, app, music)
    assert client.get("/api/lookup?artist=nova&album=far").status_code == 400  # it's off
    client.put("/api/settings", json={"online_info": True})
    release = "12345678-1234-1234-1234-123456789012"
    answers = {
        "/release?": {"releases": [{"id": release, "title": "Far", "track-count": 3, "date": "1999-01-01", "artist-credit": [{"name": "Nova"}]}]},
        f"/release/{release}?": {"title": "Far", "artist-credit": [{"name": "Nova"}], "date": "2005", "release-group": {"first-release-date": "1999-02-03"},
                                 "media": [{"position": 1, "tracks": [{"position": n, "title": f"Real {n}"} for n in (1, 2, 3)]}]},
    }
    fetch = lambda self, url, limit=0: picture("blue") if "coverart" in url else json.dumps(next(a for k, a in answers.items() if k in url)).encode()
    monkeypatch.setattr("vinylocity.online.Online._fetch", fetch)
    assert client.get("/api/lookup?artist=nova&album=far").json()[0]["tracks"] == 3
    number = client.get("/api/albums").json()[0]["id"]
    assert client.post("/api/lookup", json={"album": number, "release": release}).json() == {"failed": []}
    [now] = client.get("/api/albums").json()
    assert (now["title"], now["artist"], now["tracks"]) == ("Far", "Nova", 3)
    assert [t["title"] for t in client.get("/api/tracks?sort=title").json()] == ["Real 1", "Real 2", "Real 3"]


# Checking

def noise(seconds=45, rate=44100):
    dice = np.random.default_rng(3)
    spread = np.fft.rfft(dice.standard_normal(seconds * rate))
    spread /= np.maximum(np.fft.rfftfreq(seconds * rate, 1 / rate), 60) ** 0.7
    wave = np.fft.irfft(spread)
    return wave / np.abs(wave).max() * 0.8


def test_fake_flacs_are_found(tmp_path):
    wave = noise()
    soundfile.write(tmp_path / "real.flac", wave, 44100)
    soundfile.write(tmp_path / "small.mp3", wave, 44100)
    soundfile.write(tmp_path / "fake.flac", soundfile.read(tmp_path / "small.mp3")[0], 44100)
    assert sound.listen(str(tmp_path / "real.flac"))["verdict"] == "fine"
    fake = sound.listen(str(tmp_path / "fake.flac"))
    assert fake["verdict"] == "suspicious" and 15000 < fake["cutoff"] < 20500
    assert sound.listen(str(tmp_path / "small.mp3"))["verdict"] is None


def test_tempo_and_likeness():
    rate, t = 44100, np.arange(44100 * 30) / 44100
    def beat(per_minute, tone, seed):
        hits = np.exp(-((t * per_minute / 60) % 1) * 12)
        return (np.random.default_rng(seed).standard_normal(len(t)) * 0.2 + np.sin(2 * np.pi * tone * t)) * hits * 0.3
    def look(wave):
        rows = np.lib.stride_tricks.sliding_window_view(wave.astype("float32"), sound.SIZE)[:: sound.HOP]
        return sound.describe(np.abs(np.fft.rfft(rows * np.hanning(sound.SIZE), axis=1)) ** 2, rate)
    fast, again, slow = look(beat(128, 440, 1)), look(beat(128, 450, 2)), look(beat(84, 90, 3))
    assert abs(fast[1] - 128) < 4 and abs(slow[1] - 84) < 4
    assert np.linalg.norm(fast[0] - again[0]) < np.linalg.norm(fast[0] - slow[0]) / 2


def test_report(client, app, music, tmp_path):
    album(music, "Nova", "Far")
    album(music, "Nova", "Far (Deluxe Edition)")
    album(tmp_path / "two", "Nova", "Far", count=2)
    soundfile.write(music / "only.mp3", noise(2), 44100)
    tags.write(music / "only.mp3", {"title": "M", "artist": "Kai", "album": "Small"})
    song(music / "nameless.flac")
    source(client, app, music), source(client, app, tmp_path / "two")
    found = client.get("/api/checks").json()
    assert [(a["title"], a["tracks"]) for a in found["twice"]] == [("Far", 2)] and found["twice"][0]["extra"] > 0
    assert len(found["editions"]) == 1 and [a["title"] for a in found["upgrades"]] == ["Small"]
    assert [t["title"] for t in found["info"]] == ["nameless"]


def test_missing_albums_and_new_artists(client, app, music, monkeypatch):
    album(music, "Nova", "Far (2011 Remaster)")
    source(client, app, music)
    assert client.get("/api/missing?artist=Nova").status_code == 400
    client.put("/api/settings", json={"online_info": True})
    group = lambda title, year, kind="Album", more=(): {"title": title, "first-release-date": year, "primary-type": kind, "secondary-types": list(more)}
    def fetch(self, url, limit=0):
        assert "Vinyl" not in url
        if "/artist?" in url:
            return json.dumps({"artists": [{"id": "x", "name": "NOVA", "score": 100}]}).encode()
        if "release-group" in url:
            return json.dumps({"release-group-count": 4, "release-groups": [group("Far", "1999"), group("Gone", "2003-05-01"), group("Live", "2004", more=["Live"]), group("Ep", "2005", "EP")]}).encode()
        return json.dumps([{"name": "Kai", "score": 9}, {"name": "nova", "score": 5}]).encode()
    monkeypatch.setattr("vinylocity.online.Online._fetch", fetch)
    assert client.get("/api/missing?artist=Nova").json() == {"known": True, "missing": [{"title": "Gone", "year": 2003}]}
    assert client.get("/api/new-artists").json() == [{"name": "Kai", "because": ["Nova"]}]
    assert loose("OK Computer - 2017 Remaster") == loose("ok computer (Deluxe Edition)") and loose("Live (At Leeds)") != loose("Live")


# Suggestions

def test_suggestions_and_smart_playlists(client, app, music):
    for n, genre in enumerate(["Jazz", "Jazz", "Rock", "Rock"]):
        album(music, f"Artist {n}", f"Album {n}", count=6, year=1980 + n * 10, seconds=1, genre=genre)
    source(client, app, music)
    tracks = client.get("/api/tracks").json()
    jazz = [t for t in tracks if t["genre"] == "Jazz"]
    seed = jazz[0]
    found = client.get(f"/api/radio/{seed['id']}").json()
    assert seed["id"] not in [t["id"] for t in found] and all(t["reason"] for t in found)
    assert sum(t["genre"] == "Jazz" for t in found[:8]) >= 6
    blocked = found[0]["id"]
    client.post(f"/api/tracks/{blocked}/block", json={"value": True})
    assert blocked not in [t["id"] for t in client.get(f"/api/radio/{seed['id']}").json()]
    for t in jazz[:6]:
        app.library.end_play(app.library.start_play(t["id"], 1, ""), 1, "finished")
    mixes = client.get("/api/mixes").json()
    assert mixes[0]["name"] == "Made for today" and mixes == client.get("/api/mixes").json()
    new = client.post("/api/smart", json={"name": "Old jazz", "rules": {"genre": "jazz", "to_year": "1985", "max_plays": 0, "limit": 3}})
    assert new.json()["id"]
    songs = client.get(f"/api/smart/{new.json()['id']}").json()
    assert songs == [] or all(t["year"] <= 1985 and not t["plays"] for t in songs)
    client.post("/api/smart", json={"id": new.json()["id"], "name": "Nineties", "rules": {"from_year": 1990, "to_year": 1999}})
    assert {t["year"] for t in client.get(f"/api/smart/{new.json()['id']}").json()} == {1990}
    for bad in ({}, {"from_year": "x"}, {"sort": "x", "genre": "a"}):
        assert client.post("/api/smart", json={"name": "Bad", "rules": bad}).status_code == 400


# Soulseek

def test_passwords_are_not_readable(tmp_path):
    secrets.save(tmp_path / "k", {"password": "hunter2"})
    assert b"hunter2" not in (tmp_path / "k").read_bytes() and secrets.load(tmp_path / "k") == {"password": "hunter2"}
    (tmp_path / "k").write_bytes(b"broken")
    assert secrets.load(tmp_path / "k") is None and secrets.load(tmp_path / "none") is None


@pytest.fixture
def connected(client, app, music, tmp_path, monkeypatch):
    theirs = tmp_path / "theirs"
    for n in (1, 2, 3, 4):
        song(theirs / f"{n}.flac", 1, "blue", title=f"S{n}", artist="Nova", album="Far Away", tracknumber=n, date=2001)
    seek = app.soulseek
    seek._program.mkdir(parents=True)
    (seek._program / "slskd.exe").write_bytes(b"")
    monkeypatch.setattr(seek, "_command", lambda: [sys.executable, str(Path(__file__).with_name("fake_slskd.py")), str(theirs)])
    monkeypatch.setattr(soulseek, "SEARCH_SECONDS", 1)
    source(client, app, music)
    assert client.get("/api/soulseek/search?q=x").status_code == 400
    state = client.post("/api/soulseek/account", json={"username": "me", "password": "pa55word-xyz"}).json()
    assert state["share"] is None
    wait_for(lambda: client.get("/api/state").json()["soulseek"]["online"], 12)
    return client


def test_search_download_and_straight_into_the_library(connected, app, music, tmp_path):
    found = connected.get("/api/soulseek/search?q=nova far away").json()
    best = found[0]
    assert (best["username"], best["name"], len(best["files"]), best["lossless"]) == ("a b/c", "Nova - Far Away", 4, True)
    assert connected.post("/api/downloads", json=best | {"files": best["files"]}).status_code == 200
    wait_for(lambda: connected.get("/api/downloads").json()[0]["state"] == "done", 15)
    [now] = connected.get("/api/albums?filters=recent").json()
    assert (now["title"], now["tracks"]) == ("Far Away", 4)
    assert (music / "Nova" / "2001 - Far Away" / "04 - S4.flac").exists()
    assert not list((app.soulseek._folder / "data" / "downloads").rglob("*.flac"))
    logs = "".join(f.read_text("utf8") for f in (tmp_path / "data" / "logs").glob("*.jsonl"))
    assert "download.finished" in logs and "pa55word" not in logs and app.soulseek._key not in logs
    process = app.soulseek._process
    connected.delete("/api/soulseek/account")
    assert process.poll() is not None and not connected.get("/api/state").json()["soulseek"]["running"]


def test_only_the_expected_program_is_installed(app, tmp_path, monkeypatch):
    wrong = tmp_path / "x.zip"
    wrong.write_bytes(b"something else")
    monkeypatch.setattr(soulseek, "DOWNLOAD", wrong.as_uri())
    app.soulseek.install()
    wait_for(lambda: app.soulseek.problem)
    assert not app.soulseek.state()["installed"] and "expected" in app.soulseek.problem


def test_every_file_of_a_song_can_be_seen_picked_and_recycled(client, app, music, monkeypatch):
    big, small = [song(music / f"{n}.flac", seconds=s, title="One", artist="Nova", album="Far", tracknumber=1) for n, s in (("a", 3), ("b", 2))]
    source(client, app, music)
    [track] = client.get("/api/tracks").json()
    assert track["files"] == 2
    url = f"/api/tracks/{track['id']}/files"
    first, second = client.get(url).json()
    assert (first["path"], second["path"]) == (str(big), str(small)) and round(second["duration"]) == 2
    assert client.post(f"{url}/{second['id']}/choose").status_code == 200
    assert app.library.files(track["id"]) == [small, big]
    app.scanner.scan(app.library.sources()[0]["id"])
    assert app.library.files(track["id"])[0] == small  # it stays chosen
    monkeypatch.setattr(organise, "recycle", lambda path: path.unlink())
    assert client.delete(f"{url}/999").status_code == 400
    assert client.delete(f"{url}/{first['id']}").status_code == 200 and not big.exists()
    assert client.delete(f"{url}/{second['id']}").status_code == 400 and small.exists()  # never the last one


def test_a_download_you_already_had_says_so(connected, app, music):
    best = connected.get("/api/soulseek/search?q=nova far away").json()[0]
    for _ in range(2):
        connected.post("/api/downloads", json=best | {"files": best["files"][:1]})
        wait_for(lambda: all(d["state"] == "done" for d in connected.get("/api/downloads").json()), 15)
    assert "2 files now" in "".join(d["message"] for d in connected.get("/api/downloads").json())
