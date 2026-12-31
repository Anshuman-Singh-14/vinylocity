"""The equaliser and the pictures that move with the music."""

import struct
import time

import numpy as np
import pytest
import soundfile

from vinylocity import engine, equaliser, visual
from test_app import app, client, full  # noqa: F401
from vinylocity.library import Refused

RATE = 44100
AUTOEQ = """Preamp: -6.3 dB
Filter 1: ON LSC Fc 105 Hz Gain 6.5 dB Q 0.70
Filter 2: ON PK Fc 125 Hz Gain -2.7 dB Q 0.55
Filter 6: ON HSC Fc 10000 Hz Gain -3.1 dB Q 0.70
Filter 9: OFF PK Fc 6639 Hz Gain 2.2 dB Q 5.82
"""


def through_mpv(folder, sound, af):
    soundfile.write(folder / "in.wav", sound.astype("float32"), RATE, subtype="FLOAT")
    player = engine.load().MPV(ao="pcm", ao_pcm_file=str(folder / "out.wav"), vid="no", osc="no", load_scripts="no", ytdl="no", af=af, audio_format="float")
    player.play(str(folder / "in.wav"))
    player.wait_for_playback(timeout=20)
    player.terminate()
    return soundfile.read(folder / "out.wav")[0]


def spectrum(sound):
    size = 8192
    pieces = np.lib.stride_tricks.sliding_window_view(sound[RATE // 2 :, 0], size)[:: size // 2]
    return (np.abs(np.fft.rfft(pieces * np.hanning(size), axis=1)) ** 2).mean(axis=0)


def test_mpv_does_what_the_curve_shows(tmp_path):
    eq = {"on": True, "preset": "x", "gains": [5, 3, 0, -4, 0, 2, 0, 0, -3, 4], "headphone": equaliser.read(AUTOEQ, "HD")}
    assert equaliser.fits(eq) and len(eq["headphone"]["filters"]) == 3  # the switched-off one is left out
    noise = np.random.default_rng(1).normal(size=(RATE * 5, 2)) * 0.05
    changed = 10 * np.log10(spectrum(through_mpv(tmp_path, noise, equaliser.chain(eq))) / spectrum(noise))
    for hertz in (60, 125, 250, 1000, 3000, 8000, 14000):
        at = round(hertz * 8192 / RATE)
        wide = max(1, at // 20)
        expected = equaliser.response(equaliser.filters(eq), hertz, RATE) + equaliser.headroom(eq)
        assert changed[at - wide : at + wide + 1].mean() == pytest.approx(expected, abs=0.6), hertz
    assert equaliser.headroom(eq) < -5


def test_boosts_cannot_distort_and_off_touches_nothing(tmp_path):
    for name, gains in equaliser.PRESETS.items():
        eq = equaliser.OFF | {"on": True, "gains": gains}
        assert max(equaliser.response(equaliser.filters(eq), f) for f in np.geomspace(20, 20000, 300)) + equaliser.headroom(eq) < 0.05, name
    assert equaliser.chain(equaliser.OFF) == ""
    sound = np.random.default_rng(2).normal(size=(RATE, 2)) * 0.1
    assert np.array_equal(through_mpv(tmp_path, sound, "").astype("float32"), sound.astype("float32"))


def test_only_sensible_equalisers_are_accepted():
    with pytest.raises(Refused):
        equaliser.read("hello", "x")
    good = dict(equaliser.OFF)
    for bad in ({"gains": [0] * 9}, {"gains": [float("nan")] * 10}, {"gains": [99] * 10}, {"on": 1}, {"headphone": {"name": "x"}}, {"more": 1},
                {"headphone": {"name": "x", "by": "", "filters": [{"kind": "PK,volume=99", "f": 100, "gain": 1, "q": 1}]}}):
        assert not equaliser.fits(good | bad)


def test_headphones_come_from_the_list(tmp_path, monkeypatch):
    asked = []

    def fetch(self, path):
        asked.append(path)
        return "# Index\n- [Nova One](./someone/over-ear/Nova%20One) by someone\n- [Nova One](./oratory1990/over-ear/Nova%20One) by oratory1990\n" if path == "INDEX.md" else AUTOEQ

    monkeypatch.setattr(equaliser.Headphones, "_fetch", fetch)
    phones = equaliser.Headphones(tmp_path, None)
    assert [r["by"] for r in phones.search("nova")] == ["oratory1990", "someone"] and phones.search("zzz") == []
    assert phones.get("oratory1990/over-ear/Nova%20One")["name"] == "Nova One"
    assert asked == ["INDEX.md", "oratory1990/over-ear/Nova%20One/Nova%20One%20ParametricEQ.txt"]
    with pytest.raises(Refused):
        phones.get("../../elsewhere")


def read(data):
    name, fps, width, rows = struct.unpack("<4sHHI", data[:12])
    assert name == b"SND1" and width == visual.BANDS + visual.EXTRA
    return np.frombuffer(data[12:], "uint8").reshape(rows, width) / 255, fps


@pytest.mark.parametrize("rate", [44100, 96000])
def test_pictures_match_the_sound(tmp_path, rate):
    seconds = np.arange(rate * 25) / rate
    sound = np.where(seconds < 10, np.sin(2 * np.pi * 100 * seconds), np.where(seconds < 20, np.sin(2 * np.pi * 5000 * seconds), 0)) * 0.5
    soundfile.write(tmp_path / "a.flac", sound, rate)
    picture, fps = read(visual.analyse(str(tmp_path / "a.flac")))
    assert len(picture) == pytest.approx(25 * fps, abs=2)
    edges = np.geomspace(visual.LOW, visual.HIGH, visual.BANDS + 1)
    band = lambda hertz: np.searchsorted(edges, hertz) - 1
    assert abs(picture[5 * fps, :64].argmax() - band(100)) <= 1 and abs(picture[15 * fps, :64].argmax() - band(5000)) <= 1
    assert picture[24 * fps, :64].max() == 0
    change = np.flatnonzero(picture[:, band(5000)] > 0.5)[0] / fps
    assert change == pytest.approx(10, abs=0.05)  # in step with the sound


def test_beats_are_found(tmp_path):
    rng, sound = np.random.default_rng(3), np.zeros(RATE * 12)
    times = np.arange(1, 11, 0.5)
    for at in times:
        length = RATE // 6
        t = np.arange(length) / RATE
        sound[int(at * RATE) :][:length] += (np.sin(2 * np.pi * 60 * t) + rng.normal(size=length) * 0.2) * np.exp(-t * 25) * 0.6
    soundfile.write(tmp_path / "a.wav", sound, RATE)
    picture, fps = read(visual.analyse(str(tmp_path / "a.wav")))
    found = np.flatnonzero(picture[:, -1] > 0.3) / fps
    assert len(found) == pytest.approx(len(times), abs=1)
    assert all(abs(times - f).min() < 0.08 for f in found)


def test_through_the_app(full, app):
    client = full
    track = client.get("/api/tracks").json()[0]["id"]
    data = client.get(f"/api/visual/{track}")
    assert data.status_code == 200 and data.content[:4] == b"SND1"
    assert client.get("/api/visual/99999").status_code == 204
    eq = equaliser.OFF | {"on": True, "gains": [3.0] + [0.0] * 9}
    client.post("/api/player/play", json={"tracks": [track]})
    assert client.put("/api/settings", json={"equaliser": eq}).status_code == 200
    assert "equalizer@b0" in str(app.player._mpv.af)
    eq = eq | {"gains": [6.0] + [0.0] * 9}
    client.put("/api/settings", json={"equaliser": eq})  # a slider that moves while it plays
    time.sleep(0.8)
    assert "g=6.00" in str(app.player._mpv.af)
    client.put("/api/settings", json={"equaliser": eq | {"on": False}})
    assert not app.player._mpv.af
    assert client.put("/api/settings", json={"equaliser": eq | {"gains": [0]}}).status_code == 422
