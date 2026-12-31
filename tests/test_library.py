import shutil
import time

import pytest
from conftest import album, song
from mutagen.flac import FLAC

from vinylocity.library import Refused, for_sorting, main_artist, plain


def add(library, scanner, folder):
    source = library.add_source(str(folder))
    scanner.scan(source)
    return source


def test_text_helpers():
    assert plain(" Björk ") == "bjork"
    assert for_sorting("The Beatles") == "beatles" and for_sorting("The The") == "the" and for_sorting("A") == "a"
    assert main_artist("Nova feat. Kai") == "Nova" and main_artist("Daft Punk") == "Daft Punk"


def test_scan_finds_albums_covers_and_colors(library, scanner, music):
    album(music)
    song(music / "Loose Idea.flac")
    add(library, scanner, music)
    [found] = library.albums()
    assert (found["title"], found["artist"], found["year"], found["tracks"]) == ("First Light", "Nova", 2001, 3)
    assert found["lossless"] == 1 and found["cover"] and found["colors"][0].startswith("#f")
    songs = library.tracks()
    assert len(songs) == 4
    loose = next(s for s in songs if s["title"] == "Loose Idea")
    assert loose["artist"] == "Unknown artist" and loose["album"] is None


def test_second_scan_reads_nothing_and_notices_changes(library, scanner, music):
    files = album(music)
    source = add(library, scanner, music)
    assert scanner.scan(source)["new"] == 0
    files[0].unlink()
    tagged = FLAC(files[1])
    tagged["title"] = "Renamed"
    tagged.save()
    result = scanner.scan(source)
    assert (result["new"], result["gone"]) == (1, 1)
    assert {t["title"] for t in library.tracks()} == {"Renamed", "First Light 3"}


def test_history_survives_moving_and_retagging(library, scanner, music):
    files = album(music, count=1, seconds=1)
    source = add(library, scanner, music)
    track = library.tracks()[0]["id"]
    library.end_play(library.start_play(track, 1, ""), 1, "finished")
    library.favourite(track, True)
    (music / "elsewhere").mkdir()
    moved = shutil.move(files[0], music / "elsewhere" / "x.flac")
    scanner.scan(source)
    tagged = FLAC(moved)
    tagged["title"] = "New name"
    tagged.save()
    scanner.scan(source)
    [now] = library.tracks()
    assert now["id"] == track and now["title"] == "New name" and now["plays"] == 1 and now["favourite"]


def test_deleted_file_that_comes_back_keeps_its_plays(library, scanner, music, tmp_path):
    [file] = album(music, count=1)
    source = add(library, scanner, music)
    library.end_play(library.start_play(library.tracks()[0]["id"], 0.5, ""), 0.5, "finished")
    shutil.move(file, tmp_path / "away.flac")
    scanner.scan(source)
    assert library.tracks() == [] and library.albums() == []
    shutil.move(tmp_path / "away.flac", file)
    scanner.scan(source)
    assert library.tracks()[0]["plays"] == 1


def test_same_album_twice_shows_once_and_plays_from_pc(library, scanner, music, hdd):
    album(hdd.path)
    album(music)
    far = hdd.add(library)
    scanner.scan(far)
    assert library.tracks()[0]["on_pc"] == 0
    add(library, scanner, music)
    assert len(library.albums()) == 1 and len(library.tracks()) == 3
    files = library.files(library.tracks()[0]["id"])
    assert len(files) == 2 and files[0].is_relative_to(music)


def test_unplugged_drive_greys_out_and_forgets_nothing(library, scanner, hdd, tmp_path):
    album(hdd.path)
    source = hdd.add(library)
    scanner.scan(source)
    hdd.path.rename(tmp_path / "unplugged")
    assert library.check_sources() is True
    assert scanner.scan(source) == {}
    assert [a["available"] for a in library.albums()] == [0]
    assert library.albums(filters=["available"]) == []
    assert library.files(library.tracks()[0]["id"]) == []
    (tmp_path / "unplugged").rename(hdd.path)
    assert library.check_sources() and library.albums()[0]["available"] == 1


def test_sorting_filters_and_grouping(library, scanner, music):
    album(music, "The Zebras", "Alpha", year=1990)
    album(music, "Nova", "Later", year=2010, cover=None)
    album(music, "Nova", "Earlier", year=2005)
    song(music / "comp" / "1.flac", title="A", artist="X", album="Mix", albumartist="Various Artists")
    song(music / "comp" / "2.flac", title="B", artist="Y feat. Z", album="Mix", albumartist="Various Artists")
    add(library, scanner, music)
    names = lambda **how: [a["title"] for a in library.albums(**how)]
    assert names(sort="artist", then="year") == ["Earlier", "Later", "Mix", "Alpha"]
    assert names(sort="artist", then="year", reverse=True) == ["Alpha", "Mix", "Earlier", "Later"]
    assert names(sort="title") == ["Alpha", "Earlier", "Later", "Mix"]
    assert names(sort="year")[-1] == "Mix"  # no year goes last
    for sort in ("added", "played", "plays", "duration", "quality"):
        assert len(names(sort=sort, reverse=True)) == 4 and len(library.tracks(sort=sort)) == 11
    track = library.tracks()[0]["id"]
    library.end_play(library.start_play(track, 0.5, ""), 0.5, "finished")
    assert len(library.tracks(filters=["never"])) == 10 and len(library.tracks(filters=["recent", "lossless"])) == 11
    assert [a["name"] for a in library.artists()] == ["Nova", "Various Artists", "The Zebras"]


def test_search_ignores_accents_and_order(library, scanner, music):
    album(music, "Björk", "Homogenic")
    add(library, scanner, music)
    found = library.search("homogenic bjork")
    assert len(found["albums"]) == 1 and len(found["songs"]) == 3
    assert library.search("%") == {"albums": [], "songs": []} and library.search(" ")["songs"] == []


def test_folders(library, scanner, music):
    album(music)
    song(music / "top.flac")
    source = add(library, scanner, music)
    top = library.folder(source, "")
    assert top["folders"] == [{"name": "Nova", "tracks": 3}] and [s["title"] for s in top["songs"]] == ["top"]
    assert len(library.folder(source, "Nova\\First Light")["songs"]) == 3


def test_sources_cannot_overlap_and_removing_keeps_files(library, scanner, music):
    files = album(music)
    source = add(library, scanner, music)
    for folder in (music, music / "Nova", music.parent):
        with pytest.raises(Refused):
            library.add_source(str(folder))
    library.remove_source(source)
    assert library.tracks() == [] and all(f.exists() for f in files)


def test_broken_file_does_not_stop_the_scan(library, scanner, music):
    album(music)
    (music / "bad.flac").write_bytes(b"not music")
    result = scanner.scan(library.add_source(str(music)))
    assert result["broken"] == 1 and len(library.tracks()) == 3


def test_big_scan_uses_other_processes(library, scanner, music):
    for number in range(9):
        album(music, "Nova", f"Album {number}", count=8, seconds=0.05)
    scanner.scan(library.add_source(str(music)))
    assert len(library.tracks()) == 72 and len(library.albums()) == 9


def test_playlists_and_stats(library, scanner, music):
    album(music, seconds=1)
    add(library, scanner, music)
    ids = [t["id"] for t in library.tracks()]
    mix = library.create_playlist("Mix")
    library.add_to_playlist(mix, [ids[2], ids[0], ids[2]])
    rows = library.tracks(playlist=mix)
    assert [r["id"] for r in rows] == [ids[2], ids[0], ids[2]]
    library.remove_from_playlist(mix, rows[0]["entry"])
    assert library.playlists()[0]["tracks"] == 2
    library.end_play(library.start_play(ids[0], 1, ""), 1, "finished")
    library.end_play(library.start_play(ids[1], 1, ""), 0.1, "skipped")
    total = library.stats()["total"]
    assert (total["plays"], total["skips"]) == (1, 1) and library.stats(7)["songs"][0]["id"] == ids[0]
    lobby = library.lobby()
    assert len(lobby["continue"]) == 1 and len(lobby["recent"]) == 1


def test_changes_are_noticed_by_themselves(library, scanner, music):
    from conftest import wait_for

    library.add_source(str(music))
    scanner.start()
    try:
        time.sleep(1.2)  # until it watches
        album(music)
        wait_for(lambda: len(library.tracks()) == 3, 10)
    finally:
        scanner.stop()


def test_wrongly_labelled_files_do_not_hide_the_real_song(library, scanner, music, tmp_path):
    [real] = album(music, count=1, seconds=12)
    [wrong] = album(tmp_path / "other", count=1, seconds=6)
    source = add(library, scanner, music)
    [track] = library.tracks()
    library.end_play(library.start_play(track["id"], 12, ""), 12, "finished")
    for name in ("01 (2).flac", "01 (3).flac"):
        shutil.copy(wrong, real.with_name(name))
        scanner.scan(source)
    songs = {round(t["duration"]): t for t in library.tracks()}
    assert set(songs) == {6, 12} and len(library.albums()) == 1
    assert library.files(songs[12]["id"]) == [real] and songs[12]["plays"] == 1
    assert len(library.files(songs[6]["id"])) == 2  # equally long, so these are copies
    shutil.copy(real, real.with_name("01 (4).flac"))
    scanner.scan(source)
    assert len(library.files(songs[12]["id"])) == 2 and len(library.tracks()) == 2


def test_songs_put_together_by_an_older_version_are_split(library, scanner, music, tmp_path, monkeypatch):
    from vinylocity import db, library as module
    [real] = album(music, count=1, seconds=12)
    [wrong] = album(tmp_path / "other", count=1, seconds=6)
    shutil.copy(wrong, real.with_name("01 (2).flac"))
    monkeypatch.setattr(module, "SAME_LENGTH", 999)
    source = add(library, scanner, music)
    assert len(library.tracks()) == 1
    monkeypatch.setattr(module, "SAME_LENGTH", 3)
    library.db.run("UPDATE files SET duration = NULL")
    library.db.run(db.LENGTHS[db.LENGTHS.index("UPDATE"):])
    scanner.scan(source)
    songs = {round(t["duration"]): t["id"] for t in library.tracks()}
    assert set(songs) == {6, 12} and library.files(songs[12]) == [real]
