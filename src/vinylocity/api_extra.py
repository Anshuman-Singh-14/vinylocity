"""The rest of what the page can ask for: checking, tidying, editing, suggestions and Soulseek."""

import base64

from fastapi import FastAPI, Response
from pydantic import BaseModel

from vinylocity import checks, equaliser
from vinylocity.library import Refused


class Edit(BaseModel):
    tracks: list[int]
    changes: dict = {}
    in_files: bool = False
    cover: str | None = None


class Lookup(BaseModel):
    album: int
    release: str
    in_files: bool = False
    cover: bool = True


class Sources(BaseModel):
    sources: list[int]


class Mode(BaseModel):
    mode: str


class Rules(BaseModel):
    name: str
    rules: dict
    id: int | None = None


class Account(BaseModel):
    username: str
    password: str = ""
    share: str | None = None


class Wanted(BaseModel):
    username: str
    folder: str
    files: list[dict]


class Headphone(BaseModel):
    path: str


class EqualiserFile(BaseModel):
    text: str
    name: str = ""


class On(BaseModel):
    value: bool


def add(app: FastAPI, *, library, organiser, editor, listener, online, recommender, smart, soulseek, headphones, visuals, live) -> None:
    # Checking

    @app.get("/api/checks")
    def report() -> dict:
        return checks.report(library) | {"listening": listener.progress, "waiting": len(listener.waiting())}

    @app.post("/api/checks/start")
    def start_checking() -> None:
        listener.wake(now=True)

    @app.get("/api/missing")
    def missing(artist: str) -> dict:
        return online.missing(artist)

    # Tidying

    @app.get("/api/sources/{source}/tidy")
    def tidy_preview(source: int) -> dict:
        moves = organiser.preview(source)
        return {"moves": moves[:500], "count": len(moves)}

    @app.post("/api/sources/{source}/mode")
    def mode(source: int, body: Mode) -> dict:
        return organiser.set_mode(source, body.mode)

    @app.get("/api/tidy/last")
    def last() -> dict | None:
        return organiser.last()

    @app.post("/api/tidy/undo")
    def undo() -> dict:
        return organiser.undo()

    @app.post("/api/merge/preview")
    def merge_preview(body: Sources) -> dict:
        found = organiser.merge_preview(body.sources)
        originals = organiser.originals(body.sources)
        del found["files"]
        return found | {"originals": len(originals), "originals_size": sum(size for _, size in originals)}

    @app.post("/api/merge")
    def merge(body: Sources) -> dict:
        return {"songs": organiser.merge(body.sources)}

    @app.post("/api/merge/recycle")
    def recycle(body: Sources) -> dict:
        return organiser.recycle_originals(body.sources)

    @app.delete("/api/kept/{track}")
    def remove_kept(track: int) -> None:
        organiser.remove_kept(track)

    # Editing

    @app.post("/api/edit")
    def edit(body: Edit) -> dict:
        return editor.change(body.tracks, body.changes, body.in_files, body.cover)

    @app.get("/api/lookup")
    def lookup(artist: str, album: str) -> list[dict]:
        return online.releases(artist, album)

    @app.post("/api/lookup")
    def use_lookup(body: Lookup) -> dict:
        """Give the songs of an album the tags of a release, matched by disc and number, or by order."""
        songs, release = library.tracks(album=body.album), online.release(body.release)
        if not songs:
            raise Refused("That album isn't in the library any more.")
        wanted = {(t["disc_no"], t["track_no"]): t for t in release["tracks"]}
        pairs = [(s, wanted.get((s["disc_no"] or 1, s["track_no"]))) for s in songs]
        if any(match is None for _, match in pairs):
            if len(songs) != len(release["tracks"]):
                raise Refused(f"That version has {len(release['tracks'])} songs, and yours has {len(songs)}. Pick another one.")
            pairs = list(zip(songs, release["tracks"]))
        picture = online.cover(body.release) if body.cover else b""
        cover, failed = base64.b64encode(picture).decode() if picture else None, []
        for song, match in pairs:
            changes = match | {"album": release["album"], "album_artist": release["album_artist"], "year": release["year"]}
            failed += editor.change([song["id"]], changes, body.in_files, cover)["failed"]
        return {"failed": failed}

    # Suggestions

    @app.get("/api/mixes")
    def mixes() -> list[dict]:
        return recommender.mixes()

    @app.get("/api/radio/{track}")
    def radio(track: int) -> list[dict]:
        return recommender.radio(track)

    @app.get("/api/new-artists")
    def new_artists() -> list[dict]:
        return recommender.new_artists(online)

    @app.post("/api/tracks/{track}/block")
    def block(track: int, body: On) -> None:
        recommender.block(track, body.value)

    @app.post("/api/smart")
    def save_smart(body: Rules) -> dict:
        new = smart.save(body.name, body.rules, body.id)
        live.send("smart", smart.all())
        return {"id": new}

    @app.delete("/api/smart/{number}")
    def delete_smart(number: int) -> None:
        smart.delete(number)
        live.send("smart", smart.all())

    @app.get("/api/smart/{number}")
    def smart_songs(number: int) -> list[dict]:
        return smart.songs(number)

    # Soulseek

    @app.get("/api/equaliser/presets")
    def tones() -> dict:
        return equaliser.PRESETS

    @app.get("/api/equaliser/headphones")
    def find_headphones(q: str) -> list[dict]:
        return headphones.search(q)

    @app.post("/api/equaliser/headphones")
    def get_headphones(body: Headphone) -> dict:
        return headphones.get(body.path)

    @app.post("/api/equaliser/read")
    def read_equaliser(body: EqualiserFile) -> dict:
        return equaliser.read(body.text, body.name)

    @app.delete("/api/tracks/{track}/files/{file}")
    def recycle_copy(track: int, file: int) -> None:
        organiser.recycle_copy(track, file)

    @app.get("/api/visual/{track}")
    def visual(track: int) -> Response:
        data = visuals.get(track)
        return Response(data, media_type="application/octet-stream") if data else Response(status_code=204)

    @app.post("/api/soulseek/install")
    def install() -> None:
        soulseek.install()

    @app.post("/api/soulseek/account")
    def account(body: Account) -> dict:
        soulseek.sign_in(body.username, body.password, body.share)
        return soulseek.state()

    @app.delete("/api/soulseek/account")
    def sign_out() -> None:
        soulseek.sign_out()

    @app.get("/api/soulseek/search")
    def search(q: str) -> list[dict]:
        return soulseek.search(q)

    @app.get("/api/downloads")
    def downloads() -> list[dict]:
        return soulseek.downloads()

    @app.post("/api/downloads")
    def download(body: Wanted) -> dict:
        return {"id": soulseek.download(body.username, body.folder, body.files)}

    @app.delete("/api/downloads/{number}")
    def cancel(number: int) -> None:
        soulseek.cancel(number)
