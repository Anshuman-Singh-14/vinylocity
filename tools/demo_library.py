"""Makes a made-up music library to try the app with: python tools/demo_library.py dev-data/music 300"""

import colorsys
import io
import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import soundfile
from mutagen.flac import FLAC, Picture
from PIL import Image, ImageDraw, ImageFilter

FIRST = "Velvet Paper Hollow Neon Quiet Golden Static Winter Crimson Distant Electric Lunar Amber Silver".split()
LAST = "Harbour Lions Signal Garden Motel Parade Theory Rivers Machine Orchard Avenue Ghosts Satellites".split()
WORDS = "Midnight Glass Summer Echo Fever Letters Ocean Shadow Gravity Honey Thunder Mirror Paradise Smoke".split()
GENRES = "Rock Electronic Jazz Soul Ambient Hip-Hop".split()
LINES = ["City lights are fading slow", "Every window keeps a glow", "Turn the record, let it spin",
         "Let the quiet morning in", "", "We were static on the line", "Two small echoes keeping time",
         "Hold the needle, hold the night", "Till the room is full of light"]


def art(chance: random.Random) -> bytes:
    hue, size = chance.random(), 600
    shade = lambda h, l, s: tuple(int(c * 255) for c in colorsys.hls_to_rgb(h % 1, l, s))
    image = Image.new("RGB", (size, size), shade(hue, 0.2, 0.6))
    draw = ImageDraw.Draw(image)
    for _ in range(7):
        x, y, r = chance.randint(0, size), chance.randint(0, size), chance.randint(60, 280)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=shade(hue + chance.choice((0, 0.06, 0.45)), chance.uniform(0.3, 0.65), 0.75))
    image = image.filter(ImageFilter.GaussianBlur(chance.choice((0, 3, 30))))
    data = io.BytesIO()
    image.save(data, "JPEG", quality=88)
    return data.getvalue()


def album(job) -> None:
    root, number = job
    chance = random.Random(number)
    artist = f"{FIRST[number % 14]} {LAST[number * 5 % 13]}" if number % 5 else f"The {LAST[number % 13]}"
    title, year = f"{chance.choice(WORDS)} {chance.choice(WORDS)}", chance.randint(1968, 2026)
    folder = root / artist / f"{year} - {title}"
    folder.mkdir(parents=True, exist_ok=True)
    picture = Picture()
    picture.type, picture.mime, picture.data = 3, "image/jpeg", art(chance)
    for track in range(1, 9):
        seconds, rate = chance.randint(40, 75), 11025
        t = np.arange(seconds * rate) / rate
        file = folder / f"{track:02} - Song {track}.flac"
        soundfile.write(file, np.sin(t * math.tau * 220 * 2 ** (track / 12)) * 0.004, rate, subtype="PCM_16")
        tags = FLAC(file)
        tags.update(title=f"{chance.choice(WORDS)} {chance.choice(LAST)}", artist=artist, album=title,
                    albumartist=artist, tracknumber=str(track), date=str(year), genre=GENRES[number % 6])
        if track != 3:
            tags["lyrics"] = "\n".join(f"[00:{2 + i * 4:02}.00]{line}" for i, line in enumerate(LINES))
        tags.add_picture(picture)
        tags.save()


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(album, [(Path(sys.argv[1]), n) for n in range(int(sys.argv[2]))]))
