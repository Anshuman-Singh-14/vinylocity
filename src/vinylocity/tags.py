"""Reads what a music file says about itself. Runs in a separate process during big scans."""

import base64
import colorsys
import hashlib
import io
import json
import os
import re
import shutil
from pathlib import Path

import mutagen
import mutagen.id3
from mutagen.asf import ASFTags
from mutagen.flac import Picture
from mutagen.id3 import ID3
from mutagen.mp4 import MP4Cover, MP4Tags
from PIL import Image

EXTENSIONS = {
    ".flac", ".mp3", ".m4a", ".m4b", ".aac", ".ogg", ".oga", ".opus", ".wav", ".aif", ".aiff",
    ".wma", ".ape", ".wv", ".tta", ".mpc", ".dsf", ".dff",
}
LOSSLESS = {".flac", ".wav", ".aif", ".aiff", ".ape", ".wv", ".tta", ".dsf", ".dff"}
COVER_NAMES = ("cover", "folder", "front", "album", "artwork")
SIZES = {"small": 360, "large": 1200}

# What each kind of tag calls the same thing: ID3, MP4, and the rest (Vorbis, APE).
NAMES = {
    "title": ("TIT2", "\xa9nam", "title"),
    "artist": ("TPE1", "\xa9ART", "artist"),
    "album_artist": ("TPE2", "aART", "albumartist"),
    "album": ("TALB", "\xa9alb", "album"),
    "track": ("TRCK", "trkn", "tracknumber"),
    "disc": ("TPOS", "disk", "discnumber"),
    "date": ("TDRC", "\xa9day", "date"),
    "genre": ("TCON", "\xa9gen", "genre"),
    "compilation": ("TCMP", "cpil", "compilation"),
}
OTHER_NAMES = {
    "album_artist": ("album artist", "WM/AlbumArtist"), "track": ("track", "WM/TrackNumber"),
    "date": ("year", "WM/Year"), "title": ("Title",), "artist": ("Author",),
    "album": ("WM/AlbumTitle",), "genre": ("WM/Genre",), "disc": ("disc", "WM/PartOfSet"),
}


def _text(tags, field: str) -> str:
    id3, mp4, other = NAMES[field]
    if isinstance(tags, ID3):
        frame = tags.get(id3)
        value = [str(part) for part in frame.text] if frame else None
    elif isinstance(tags, MP4Tags):
        value = tags.get(mp4)
    else:
        value = next(
            (tags[name] for name in (other, *OTHER_NAMES.get(field, ())) if name in tags), None
        )
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else ""
    if isinstance(value, (list, tuple)):
        first = value[0] if value else ""
        if isinstance(first, tuple):  # MP4 track numbers: (number, total)
            return str(first[0] or "")
        value = ", ".join(dict.fromkeys(str(part).strip() for part in value))
    return str(value).replace("\0", ", ").strip()


def _number(text: str) -> int | None:
    found = re.match(r"\s*(\d+)", text)
    return int(found[1]) if found else None


def _embedded_picture(audio) -> bytes | None:
    tags = audio.tags
    pictures = getattr(audio, "pictures", None)
    if pictures:
        return next((p.data for p in pictures if p.type == 3), pictures[0].data)
    if isinstance(tags, ID3):
        frames = tags.getall("APIC")
        return next((f.data for f in frames if f.type == 3), frames[0].data) if frames else None
    if isinstance(tags, MP4Tags):
        return bytes(tags["covr"][0]) if tags.get("covr") else None
    if tags is not None and "metadata_block_picture" in tags:
        return Picture(base64.b64decode(tags["metadata_block_picture"][0])).data
    return None


def _folder_picture(folder: Path) -> bytes | None:
    pictures = {}
    for entry in os.scandir(folder):
        stem, ext = os.path.splitext(entry.name.lower())
        if ext in (".jpg", ".jpeg", ".png", ".webp"):
            pictures[stem] = entry.path
    for name in COVER_NAMES:
        for stem, path in pictures.items():
            if stem.startswith(name):
                return Path(path).read_bytes()
    return Path(next(iter(pictures.values()))).read_bytes() if len(pictures) == 1 else None


def pick_colors(image: Image.Image) -> list[str]:
    """Two colours that stand for the picture: the strongest, and one that differs from it."""
    small = image.convert("RGB").resize((72, 72)).quantize(12, kmeans=1)
    palette = small.getpalette()
    ranked = []
    for count, index in small.getcolors():
        r, g, b = (part / 255 for part in palette[index * 3 : index * 3 + 3])
        hue, light, strength = colorsys.rgb_to_hls(r, g, b)
        # Strong colours win over large grey areas; nearly black or white ones hardly count.
        usable = max(0.0, 1 - abs(light - 0.5) * 1.7)
        ranked.append(((count / 5184) ** 0.5 * (0.08 + strength * usable), hue, (r, g, b)))
    ranked.sort(reverse=True)
    first = ranked[0]

    def differs(item) -> float:
        gap = abs(item[1] - first[1])
        return item[0] * (0.4 + min(gap, 1 - gap) * 2)

    second = max(ranked[1:], key=differs, default=first)
    return ["#" + "".join(f"{round(part * 255):02x}" for part in item[2]) for item in (first, second)]


def save_cover(data: bytes, folder: Path) -> str | None:
    """Save small and large copies. Gives the name to ask for them by, or None if unreadable."""
    name = hashlib.sha1(data).hexdigest()[:20]
    info = folder / f"{name}.json"
    if info.exists():
        return name
    try:
        with Image.open(io.BytesIO(data)) as image:
            image = image.convert("RGB")
            for size, pixels in SIZES.items():
                copy = image.copy()
                copy.thumbnail((pixels, pixels), Image.Resampling.LANCZOS)
                part = folder / f"{name}-{size}.{os.getpid()}.part"
                copy.save(part, "WEBP", quality=84, method=2)
                part.replace(folder / f"{name}-{size}.webp")
            info.write_text(json.dumps(pick_colors(image)))  # last: says the rest is complete
    except Exception:  # broken pictures are common, and Pillow raises many kinds of errors
        return None
    return name


def read(path: str, covers: str) -> dict:
    """Everything the library wants to know about one file."""
    file = Path(path)
    ext = file.suffix.lower()
    stat = file.stat()
    found = {"size": stat.st_size, "mtime": stat.st_mtime}
    audio = mutagen.File(file)
    if audio is None:
        raise ValueError("not a music file that can be read")
    info, tags = audio.info, audio.tags if audio.tags is not None else {}
    text = {field: _text(tags, field) for field in NAMES}
    codec = ext[1:]
    lossless = ext in LOSSLESS
    if ext in (".m4a", ".m4b") and str(getattr(info, "codec", "")).startswith("alac"):
        codec, lossless = "alac", True
    title, number = text["title"], _number(text["track"])
    needs_info = not title or not text["album"]
    if not title:
        title = file.stem
        if number is None and (match := re.match(r"(\d{1,3})\s*[-. ]\s*(?=\D)(.+)", title)):
            number, title = int(match[1]), match[2]
    picture = _embedded_picture(audio)
    cover = save_cover(picture, Path(covers)) if picture else None
    # A folder of loose files can have any picture in it, so only albums use the folder's.
    if not cover and text["album"] and (picture := _folder_picture(file.parent)):
        cover = save_cover(picture, Path(covers))
    year = re.search(r"\d{4}", text["date"])
    return found | {
        "title": title,
        "artist": text["artist"] or text["album_artist"] or "Unknown artist",
        "album": text["album"],
        "album_artist": "Various Artists"
        if text["compilation"] in ("1", "True") and not text["album_artist"]
        else text["album_artist"],
        "track_no": number,
        "disc_no": _number(text["disc"]),
        "year": int(year[0]) if year else None,
        "genre": text["genre"] or None,
        "duration": float(getattr(info, "length", 0) or 0),
        "codec": codec,
        "lossless": lossless,
        "bitrate": int(getattr(info, "bitrate", 0) or 0) or None,
        "sample_rate": getattr(info, "sample_rate", None),
        "bit_depth": getattr(info, "bits_per_sample", None) if lossless else None,
        "cover": cover,
        "needs_info": needs_info,
    }


def read_many(paths: list[str], covers: str) -> list[dict]:
    """Like read(), but a broken file gives {"error": ...}, so it can't stop the scan."""
    results = []
    for path in paths:
        try:
            results.append(read(path, covers))
        except Exception as error:
            results.append({"error": f"{type(error).__name__}: {error}"})
    return results


def write(path: Path, changes: dict, picture: bytes | None = None) -> None:
    """Change the tags inside a file. Works on a copy, so a failure can't damage the original."""
    part = path.with_name(f"{path.stem}.editing{path.suffix}")
    try:
        shutil.copy2(path, part)
        audio = mutagen.File(part)
        if audio is None:
            raise ValueError("not a music file that can be changed")
        if audio.tags is None:
            audio.add_tags()
        tags = audio.tags
        for field, value in changes.items():
            id3, mp4, other = NAMES[{"track_no": "track", "disc_no": "disc", "year": "date"}.get(field, field)]
            value = "" if value is None else str(value)
            if isinstance(tags, ID3):
                tags.delall(id3)
                if value:
                    tags.add(getattr(mutagen.id3, id3)(encoding=3, text=[value]))
            elif isinstance(tags, MP4Tags):
                tags.pop(mp4, None)
                if value:
                    tags[mp4] = [(int(value), 0)] if mp4 in ("trkn", "disk") else [value]
            elif isinstance(tags, ASFTags):
                raise ValueError("WMA files can't be changed. Keep the change in the app instead.")
            else:
                for name in (other, *OTHER_NAMES.get(field, ())):
                    if name in tags:
                        del tags[name]
                if value:
                    tags[other] = value
        if picture:
            _set_picture(audio, picture)
        audio.save()
        if abs(mutagen.File(part).info.length - mutagen.File(path).info.length) > 0.1:
            raise OSError("the changed copy doesn't match the original")
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def _set_picture(audio, data: bytes) -> None:
    with Image.open(io.BytesIO(data)) as image:
        kind, (width, height) = image.format, image.size
    if kind not in ("JPEG", "PNG"):
        raise ValueError("The cover has to be a JPEG or PNG picture.")
    mime, tags = f"image/{kind.lower()}", audio.tags
    if isinstance(tags, ID3):
        tags.delall("APIC")
        tags.add(mutagen.id3.APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
    elif isinstance(tags, MP4Tags):
        form = MP4Cover.FORMAT_JPEG if kind == "JPEG" else MP4Cover.FORMAT_PNG
        tags["covr"] = [MP4Cover(data, imageformat=form)]
    else:
        picture = Picture()
        picture.type, picture.mime, picture.data = 3, mime, data
        picture.width, picture.height, picture.depth = width, height, 24
        if hasattr(audio, "add_picture"):
            audio.clear_pictures()
            audio.add_picture(picture)
        else:
            tags["metadata_block_picture"] = [base64.b64encode(picture.write()).decode()]


def lyrics(path: Path) -> str | None:
    """Lyrics from a .lrc file next to the song, or from inside it."""
    beside = path.with_suffix(".lrc")
    if beside.exists():
        data = beside.read_bytes()
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
    audio = mutagen.File(path)
    tags = audio.tags if audio is not None else None
    if not tags:
        return None
    if isinstance(tags, ID3):
        frames = tags.getall("USLT")
        return frames[0].text if frames else None
    if isinstance(tags, MP4Tags):
        return tags["\xa9lyr"][0] if tags.get("\xa9lyr") else None
    for name in ("syncedlyrics", "lyrics", "unsyncedlyrics"):
        if name in tags:
            value = tags[name]
            return str(value[0] if isinstance(value, list) else value)
    return None
