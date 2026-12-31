import time

import pytest
from conftest import album, wait_for

from vinylocity.player import Player
from vinylocity.settings import Settings


@pytest.fixture
def make(library, scanner, music, tmp_path, loom):
    players = []

    def start(count=3, seconds=0.6):
        if not library.sources():
            album(music, count=count, seconds=seconds)
            scanner.scan(library.add_source(str(music)))
        player = Player(library, Settings(tmp_path / "settings.json"), tmp_path / "queue.json",
                        loom.channel("playback"), lambda: None, audio="null")
        players.append(player)
        return player, [t["id"] for t in library.tracks()]

    yield start
    for player in players:
        player.close()


def results(library):
    return [p["result"] for p in library.db.all("SELECT result FROM plays ORDER BY id")]


def test_plays_through_the_queue_and_writes_history(make, library):
    player, ids = make(seconds=2.5)
    player.play(ids, origin="album:1")
    wait_for(lambda: results(library) == ["finished"] * 3, 12)
    heard = [p["seconds"] for p in library.db.all("SELECT seconds FROM plays")]
    assert all(1.5 < s < 3 for s in heard), heard
    assert player.current == ids[2]
    player.toggle()  # play again after the end
    wait_for(lambda: player.state()["position"] > 0.05)


def test_next_previous_jump_and_skips(make, library):
    player, ids = make(4, 20)
    player.play(ids)
    wait_for(lambda: player.state()["position"] > 0)
    player.next()
    assert player.current == ids[1] and results(library)[0] == "skipped"
    player.previous()
    assert player.current == ids[0]
    player.jump(3)
    assert player.current == ids[3]
    player.next()
    assert player.current == ids[3]  # the last one keeps playing
    player.repeat("all")
    player.next()
    assert player.current == ids[0]


def test_seek_pause_and_listened_time(make, library):
    player, ids = make(1, 30)
    player.play(ids)
    wait_for(lambda: player.state()["position"] > 0)
    player.seek(20)
    wait_for(lambda: player.state()["position"] >= 20)
    player.pause(True)
    assert player.state()["paused"]
    player.close()
    [play] = library.db.all("SELECT * FROM plays")
    assert play["result"] == "stopped" and play["seconds"] < 5


def test_repeat_one(make, library):
    player, ids = make(2, 1.5)
    player.repeat("one")
    player.play(ids)
    wait_for(lambda: len(results(library)) >= 3)
    assert player.current == ids[0]


def test_shuffle_keeps_the_song_and_can_be_undone(make):
    player, ids = make(8, 20)
    player.play(ids, start=3)
    player.shuffle(True)
    assert player.current == ids[3] and sorted(player.queue) == sorted(ids) and player.index == 0
    player.shuffle(False)
    assert player.queue == ids and player.index == 3


def test_queue_edits(make):
    player, ids = make(4, 20)
    player.play(ids[:2])
    player.add([ids[3]])
    player.add([ids[2]], now=True)
    assert player.queue == [ids[0], ids[2], ids[1], ids[3]]
    player.remove(1)
    assert player.queue == [ids[0], ids[1], ids[3]]
    player.next()
    player.remove(0)
    assert player.current == ids[1] and player.index == 0


def test_missing_and_broken_files_are_passed_over(make, library, music):
    player, ids = make(3, 2)
    first, second, third = (library.files(i)[0] for i in ids)
    second.write_bytes(b"broken")
    player.play(ids)
    wait_for(lambda: player.current == ids[2])
    wait_for(lambda: results(library)[-1] == "finished")
    assert results(library) == ["finished", "error", "finished"]


def test_autoplay_carries_on(make):
    player, ids = make(3, 1.5)
    player._settings.change(autoplay=True)
    player.similar = lambda track, skip: [i for i in ids if i not in skip][:1]
    player.play(ids[:1])
    wait_for(lambda: player.index >= 1)
    assert player.current in ids[1:]


def test_carries_on_after_a_restart(make, library):
    player, ids = make(3, 30)
    player.play(ids, start=1)
    wait_for(lambda: player.state()["position"] > 0)
    player.seek(12)
    wait_for(lambda: player.state()["position"] >= 12)
    player.close()
    again, _ = make()
    wait_for(lambda: again.state()["position"] >= 11)
    state = again.state()
    assert again.current == ids[1] and state["paused"] and results(library) == ["stopped"]
    again.toggle()
    assert results(library) == ["stopped", "playing"]
    again.next()  # the next song starts at its beginning
    wait_for(lambda: again.current == ids[2] and 0 < again.state()["position"] < 5)


def test_media_keys(make):
    player, ids = make(3, 20)
    player.play(ids)
    player._mpv.command("keypress", "NEXT")
    wait_for(lambda: player.current == ids[1])
    player._mpv.command("keypress", "PLAYPAUSE")
    wait_for(lambda: player.state()["paused"])


def test_crossfade_overlaps_two_songs(make, library):
    player, ids = make(4, 9)
    player._settings.change(crossfade=2)
    player.play([ids[0], ids[2], ids[1]])  # not in the album's order
    wait_for(lambda: player.state()["position"] > 0)
    first = player._mpv
    player.seek(5.5)
    wait_for(lambda: player.current == ids[2], 6)
    assert player._mpv is not first and player._fade
    time.sleep(1)
    one, two = first["volume-gain"], player._mpv["volume-gain"]  # halfway: both a little softer
    assert -9 < one < -0.5 and -9 < two < -0.5, (one, two)
    assert 10 ** (one / 10) + 10 ** (two / 10) == pytest.approx(1, abs=0.12)
    assert not first.idle_active and 0.3 < player.state()["position"] < 2.5
    wait_for(lambda: not player._fade)
    assert first.idle_active and player._mpv["volume-gain"] == 0
    assert results(library) == ["finished", "playing"]
    player.seek(5.5)  # and back to the first mpv
    wait_for(lambda: player.current == ids[1], 6)
    assert player._mpv is first
    player.pause(True)  # in the middle of a fade: only the new song is left
    assert not player._fade and player._spare.idle_active and player.state()["paused"]


def test_an_album_in_order_is_not_crossfaded(make):
    player, ids = make(2, 7)
    player._settings.change(crossfade=2)
    player.play(ids)
    wait_for(lambda: player.state()["position"] > 0)
    first = player._mpv
    player.seek(5.4)
    wait_for(lambda: player.current == ids[1], 6)
    assert player._mpv is first and player._spare is None


def test_skipping_during_a_fade_and_turning_the_volume(make):
    player, ids = make(4, 9)
    player._settings.change(crossfade=3)
    player.play([ids[0], ids[2], ids[1], ids[3]])
    wait_for(lambda: player.state()["position"] > 0)
    player.seek(5.8)
    wait_for(lambda: player._fade, 5)
    player.volume(33)
    assert player._mpv.volume == player._spare.volume == 33
    player.next()
    assert player.current == ids[1] and not player._fade and player._mpv["volume-gain"] == 0
    wait_for(lambda: player.state()["position"] > 0.1)


def test_sleep_timer(make, monkeypatch):
    monkeypatch.setattr("vinylocity.player.SLEEPY", 1.5)
    player, ids = make(3, 9)
    player.play(ids)
    wait_for(lambda: player.state()["position"] > 0)
    player.sleep(2 / 60)
    assert player.state()["sleep"] in (1, 2)
    wait_for(lambda: player._mpv["volume-gain"] < -3)
    wait_for(lambda: player.state()["paused"], 4)
    assert player.state()["sleep"] is None and player._mpv["volume-gain"] == 0
    player.toggle()
    player.sleep(-1)
    assert player.state()["sleep"] == "song"
    player.seek(8.4)
    wait_for(lambda: player.state()["paused"], 4)
    assert player.current == ids[0] and player.state()["sleep"] is None
