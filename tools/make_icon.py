"""Draws the icon, a record: python tools/make_icon.py app.ico"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

BIG = 1024


def record() -> Image.Image:
    image = Image.new("RGBA", (BIG, BIG))
    draw = ImageDraw.Draw(image)
    circle = lambda r, fill: draw.ellipse((BIG / 2 - r, BIG / 2 - r, BIG / 2 + r, BIG / 2 + r), fill=fill)
    circle(500, "#17171c")
    for r in range(480, 230, -26):
        circle(r, "#2a2a33")
        circle(r - 7, "#17171c")
    circle(215, "#8b6cff")
    circle(40, "#0c0b10")
    return image


if __name__ == "__main__":
    record().save(Path(sys.argv[1]), sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
