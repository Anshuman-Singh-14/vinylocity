import pytest
from conftest import album, song, wait_for
from fastapi.testclient import TestClient
from mutagen.flac import FLAC

from vinylocity import lyrics
from vinylocity.__main__ import App
from vinylocity.organise import safe
from vinylocity.settings import Settings

US = "http://127.0.0.1:5123"


@pytest.fixture
def app(tmp_path):
    app = App(tmp_path / "data", 5123, audio="null")
    yield app
    app.close()


@pytest.fixture
def client(app):
    with TestClient(app.api, base_url=US) as client:
        yield client


@pytest.fixture
def full(client, music):
    album(music, seconds=5)
    assert client.post("/api/sources", json={"path": str(music)}).status_code == 200
    wait_for(lambda: len(client.get("/api/tracks").json()) == 3)
    return client


def test_only_our_own_page_gets_an_answer(client):
    assert client.get("/api/state").status_code == 200
    assert client.get("/api/state", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/state", headers={"Host": "evil.example"}).status_code == 403
    with pytest.raises(Exception), client.websocket_connect("/api/live", headers={"Origin": "https://evil.example"}) as s:
        s.receive_text()


def test_browse_play_and_live_news(full):
    [one] = full.get("/api/albums?sort=added&then=").json()
    assert full.get(f"/covers/{one['cover']}/small").headers["content-type"] == "image/webp"
    assert full.get("/covers/..%5C..%5Clibrary/small").status_code == 404
    songs = full.get(f"/api/albums/{one['id']}").json()["songs"]
    with full.websocket_connect("/api/live", headers={"Host": "127.0.0.1:5123"}) as socket:
        full.post("/api/player/play", json={"tracks": [s["id"] for s in songs], "start": 1})
        news = next(n for n in iter(socket.receive_json, None) if n["kind"] == "player")
        assert news["data"]["track"]["id"] == songs[1]["id"]
    full.post("/api/player/set/volume", json={"value": 35})
    assert full.get("/api/state").json()["player"]["volume"] == 35
    assert full.get("/api/albums?sort=id;drop").status_code == 422
    assert full.get("/api/lobby").json()["recent"][0]["id"] == one["id"]


def test_settings_are_checked(full):
    assert full.put("/api/settings", json={"theme": "color", "color": "#ff8800"}).json()["theme"] == "color"
    for bad in ({"theme": "x"}, {"clear": 900}, {"nope": 1}, {"glass": "yes"}):
        assert full.put("/api/settings", json=bad).status_code == 422


def test_keeping_a_copy_on_the_pc(app, client, music, hdd):
    client.post("/api/sources", json={"path": str(music)})
    files = album(hdd.path, "Nova", "Far", seconds=1)
    files[0].with_suffix(".lrc").write_text("[00:00.10]hi")
    app.scanner.scan(hdd.add(app.library))
    track = client.get("/api/tracks?sort=title").json()[0]
    offer = client.post(f"/api/tracks/{track['id']}/favourite", json={"value": True}).json()["keep"]
    assert offer["album_songs"] == 3 and 0 < offer["size"] < offer["album_size"]
    client.post("/api/keep", json={"track": track["id"]})
    wait_for(lambda: client.get(f"/api/albums/{track['album_id']}").json()["songs"][0]["on_pc"])
    copy = app.library.files(track["id"])[0]
    assert copy.relative_to(music).as_posix() == "Nova/2001 - Far/01 - Far 1.flac"
    assert copy.read_bytes() == files[0].read_bytes() and copy.with_suffix(".lrc").exists() and files[0].exists()
    client.post("/api/keep", json={"track": track["id"], "album": True})
    wait_for(lambda: all(s["on_pc"] for s in client.get(f"/api/albums/{track['album_id']}").json()["songs"]))
    assert len(client.get("/api/tracks").json()) == 3 and not list(music.rglob("*.part"))
    again = client.post(f"/api/tracks/{track['id']}/favourite", json={"value": True}).json()
    assert again["keep"] is None


def test_file_names():
    assert safe('AC/DC: "Live?"') == "AC_DC_ _Live__" and safe("CON") == "_CON" and safe("...") == "_"


def test_lyrics(full, app, music):
    found = lyrics.parse("[ar:Nova]\n[offset:+500]\n[00:01.50][00:10.00]Hello\n[00:05.00]World\n")
    assert found["synced"] and [(l["at"], l["text"]) for l in found["lines"]] == [(1.0, "Hello"), (4.5, "World"), (9.5, "Hello")]
    assert lyrics.parse("one\n\ntwo")["lines"][2] == {"at": None, "text": "two"}
    track = full.get("/api/tracks").json()[0]["id"]
    assert full.get(f"/api/lyrics/{track}").json()["lines"] == []
    file = app.library.files(track)[0]
    tagged = FLAC(file)
    tagged["lyrics"] = "[00:01.00]Inside"
    tagged.save()
    assert full.get(f"/api/lyrics/{track}").json()["lines"][0]["text"] == "Inside"


def test_online_lyrics_only_when_allowed(full, app, monkeypatch):
    asked = []
    monkeypatch.setattr(lyrics, "ask_online", lambda track: asked.append(track["title"]) or "[00:01.00]La")
    track = full.get("/api/tracks").json()[0]["id"]
    full.get(f"/api/lyrics/{track}")
    assert asked == []
    full.put("/api/settings", json={"online_lyrics": True})
    assert full.get(f"/api/lyrics/{track}").json()["origin"] == "lrclib.net"
    full.get(f"/api/lyrics/{track}")
    assert len(asked) == 1  # the second time comes from the database


def test_broken_settings_file_gives_defaults(tmp_path):
    (tmp_path / "s.json").write_text('{"volume": 999, "theme": "color"')
    assert Settings(tmp_path / "s.json")["volume"] == 80


def test_logs_are_written(full, app, tmp_path):
    full.post("/api/logs", json={"records": []})
    text = "".join(f.read_text("utf8") for f in (tmp_path / "data" / "logs").rglob("*.jsonl"))
    assert "source.added" in text and '"channel":"vitals"' in text
