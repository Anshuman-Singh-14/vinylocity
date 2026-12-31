"""What the page can ask for. Only this PC, and only our own page, gets an answer."""

import asyncio
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from vinylocity import NAME, VERSION, api_extra, built, lyrics, tags
from vinylocity.library import SORTS, Library, Refused

HOST = "127.0.0.1"
WEB = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "web"
if getattr(sys, "frozen", False):
    WEB = Path(sys._MEIPASS) / "vinylocity" / "web"


class Live:
    """Sends news to every open page. Can be called from any thread."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pages: set[asyncio.Queue] = set()

    def send(self, kind: str, data=None) -> None:
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._spread, {"kind": kind, "data": data})

    def _spread(self, news: dict) -> None:
        for page in self._pages:
            page.put_nowait(news)

    async def serve(self, socket: WebSocket) -> None:
        self._loop = asyncio.get_running_loop()
        await socket.accept()
        page: asyncio.Queue = asyncio.Queue()
        self._pages.add(page)

        async def give() -> None:
            while True:
                await socket.send_json(await page.get())

        giving = asyncio.create_task(give())
        try:
            while True:
                await socket.receive_text()  # only to notice when the page goes away
        except WebSocketDisconnect:
            pass
        finally:
            self._pages.discard(page)
            giving.cancel()


class Play(BaseModel):
    tracks: list[int]
    start: int = 0
    origin: str = ""
    shuffle: bool | None = None


class Add(BaseModel):
    tracks: list[int]
    now: bool = False


class Value(BaseModel):
    value: float | bool | str


class Folder(BaseModel):
    path: str


class Name(BaseModel):
    name: str


class Tracks(BaseModel):
    tracks: list[int]


class Keep(BaseModel):
    track: int
    album: bool = False


def show_in_explorer(path: Path) -> None:
    # Explorer wants exactly this form. A file name can't contain quotes, so it can't break out.
    subprocess.Popen(f'explorer.exe /select,"{path}"')


def guard(app: FastAPI, port: int, live: Live) -> None:
    """Only answers our own page, on this PC. Also opens the line for live news."""
    us = f"{HOST}:{port}"

    def ours(headers) -> bool:
        # The Host check stops a website that points its own name at this PC. Browsers add
        # Origin themselves, so a page can't fake that either.
        return headers.get("host") == us and headers.get("origin") in (None, f"http://{us}")

    @app.middleware("http")
    async def only_us(request: Request, call_next):
        if not ours(request.headers):
            return JSONResponse({"detail": "Not allowed"}, 403)
        return await call_next(request)

    @app.exception_handler(Refused)
    async def refused(request: Request, error: Refused):
        return JSONResponse({"detail": str(error)}, 400)

    @app.websocket("/api/live")
    async def live_news(socket: WebSocket) -> None:
        if not ours(socket.headers):
            await socket.close(1008)
            return
        await live.serve(socket)


def create_app(library: Library, scanner, player, copies, settings, live: Live, loom, covers: Path,
               port: int, extra: dict, show: Callable[[Path], None] = show_in_explorer) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    log = loom.channel("ui")
    guard(app, port, live)

    @app.get("/api/state")
    def state() -> dict:
        return {"name": NAME, "version": VERSION, "built": built(), "settings": settings.all, "sources": library.sources(),
                "playlists": library.playlists(), "smart": extra["smart"].all(),
                "soulseek": extra["soulseek"].state(), "downloads": extra["soulseek"].downloads(), "player": player.state(), "scan": scanner.progress}

    # Browsing

    def check(sort: str, then: str) -> None:
        if sort not in SORTS or then and then not in SORTS:
            raise HTTPException(422, "Unknown way to sort")

    @app.get("/api/lobby")
    def lobby() -> dict:
        return library.lobby()

    @app.get("/api/albums")
    def albums(sort: str = "artist", then: str = "year", reverse: bool = False, filters: str = "",
               artist: str | None = None) -> list[dict]:
        check(sort, then)
        return library.albums(sort, then, reverse, filters.split(","), artist)

    @app.get("/api/albums/{album}")
    def one_album(album: int) -> dict:
        if not (found := library.album(album)):
            raise HTTPException(404, "That album isn't in the library any more")
        return found

    @app.get("/api/artists")
    def artists() -> list[dict]:
        return library.artists()

    @app.get("/api/tracks")
    def tracks(sort: str = "artist", then: str = "", reverse: bool = False, filters: str = "",
               artist: str | None = None) -> list[dict]:
        check(sort, then)
        return library.tracks(sort, then, reverse, filters.split(","), artist=artist)

    @app.get("/api/folders/{source}")
    def folder(source: int, path: str = "") -> dict:
        return library.folder(source, path)

    @app.get("/api/search")
    def search(q: str) -> dict:
        return library.search(q)

    @app.get("/api/stats")
    def stats(days: int | None = None) -> dict:
        return library.stats(days)

    @app.get("/api/lyrics/{track}")
    def words(track: int) -> dict:
        return lyrics.find(library, track, settings["online_lyrics"], loom.channel("lyrics"))

    @app.get("/covers/{name}/{size}")
    def cover(name: str, size: str):
        if size not in tags.SIZES or not name.isalnum():
            raise HTTPException(404)
        file = covers / f"{name}-{size}.webp"
        if not file.is_file():
            raise HTTPException(404)
        # The name comes from the picture's contents, so it never changes.
        return FileResponse(file, media_type="image/webp", headers={"Cache-Control": "public, max-age=31536000, immutable"})

    # Playing

    @app.get("/api/queue")
    def queue() -> list[dict]:
        return library.tracks(ids=list(player.queue))

    @app.post("/api/player/play")
    def play(body: Play) -> None:
        player.play(body.tracks, body.start, body.origin, body.shuffle)

    @app.post("/api/player/add")
    def add(body: Add) -> None:
        player.add(body.tracks, body.now)

    simple = {"toggle": player.toggle, "next": player.next, "previous": player.previous}
    valued = {"seek": (player.seek, float), "volume": (player.volume, float), "shuffle": (player.shuffle, bool),
              "repeat": (player.repeat, str), "jump": (player.jump, int), "sleep": (player.sleep, float), "remove": (player.remove, int)}

    @app.post("/api/player/do/{action}")
    def command(action: str) -> None:
        if action not in simple:
            raise HTTPException(404)
        simple[action]()

    @app.post("/api/player/set/{action}")
    def set_value(action: str, body: Value) -> None:
        if action not in valued:
            raise HTTPException(404)
        call, kind = valued[action]
        try:
            call(kind(body.value))
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    # Changing the library

    @app.post("/api/sources")
    def add_source(body: Folder) -> None:
        source = library.add_source(body.path)
        loom.channel("library").info("source.added", source=source, path=body.path)
        scanner.ask(source)
        live.send("library")

    @app.delete("/api/sources/{source}")
    def remove_source(source: int) -> None:
        library.remove_source(source)
        loom.channel("library").info("source.removed", source=source)
        live.send("library")

    @app.post("/api/sources/{source}/home")
    def set_home(source: int) -> None:
        library.set_home(source)
        live.send("library")

    @app.post("/api/scan")
    def scan() -> None:
        scanner.ask()

    @app.post("/api/tracks/{track}/favourite")
    def favourite(track: int, body: Value) -> dict:
        """After favouriting, "keep" says what the page can offer to copy to this PC."""
        library.favourite(track, bool(body.value))
        live.send("player", player.state())
        rows = library.tracks(ids=[track])
        if not body.value or not rows or settings["keep_copy"] == "never":
            return {"keep": None}
        if rows[0]["on_pc"] or not rows[0]["available"]:
            return {"keep": None}
        album = [t["id"] for t in library.tracks(album=rows[0]["album_id"])] if rows[0]["album_id"] else []
        songs, size = copies.wanted([track])
        album_songs, album_size = copies.wanted(album)
        return {"keep": {"track": track, "title": rows[0]["title"], "album": rows[0]["album"], "size": size,
                         "album_songs": len(album_songs), "album_size": album_size}}

    @app.post("/api/keep")
    def keep(body: Keep) -> dict:
        wanted = [body.track]
        if body.album and (rows := library.tracks(ids=wanted)) and rows[0]["album_id"]:
            wanted = [t["id"] for t in library.tracks(album=rows[0]["album_id"])]
        return {"songs": copies.keep(wanted)}

    @app.post("/api/tracks/{track}/explorer")
    def explorer(track: int, file: int | None = None) -> None:
        files = [Path(library.copy(track, file)["path"])] if file else library.files(track)
        if not files or not files[0].exists():
            raise Refused("That file can't be reached now.")
        show(files[0])

    @app.get("/api/tracks/{track}/files")
    def copies_of(track: int) -> list[dict]:
        return library.copies(track)

    @app.post("/api/tracks/{track}/files/{file}/choose")
    def choose(track: int, file: int) -> None:
        library.choose(track, file)
        live.send("library", None)

    @app.post("/api/playlists")
    def create_playlist(body: Name) -> dict:
        new = library.create_playlist(body.name)
        live.send("playlists", library.playlists())
        return {"id": new}

    @app.get("/api/playlists/{playlist}")
    def playlist(playlist: int) -> list[dict]:
        return library.tracks(playlist=playlist)

    @app.post("/api/playlists/{playlist}/tracks")
    def add_to_playlist(playlist: int, body: Tracks) -> None:
        library.add_to_playlist(playlist, body.tracks)
        live.send("playlists", library.playlists())

    @app.delete("/api/playlists/{playlist}/tracks/{entry}")
    def remove_from_playlist(playlist: int, entry: int) -> None:
        library.remove_from_playlist(playlist, entry)
        live.send("playlists", library.playlists())

    @app.delete("/api/playlists/{playlist}")
    def delete_playlist(playlist: int) -> None:
        library.delete_playlist(playlist)
        live.send("playlists", library.playlists())

    @app.put("/api/settings")
    def change_settings(body: dict) -> dict:
        if {"volume", "shuffle", "repeat"} & set(body):
            raise HTTPException(422, "The player looks after those")
        try:
            values = settings.change(**body)
        except (TypeError, ValueError) as error:
            raise HTTPException(422, str(error)) from None
        if "autoplay" in body:
            player.refresh()
        live.send("settings", values)
        return values

    @app.post("/api/logs")
    def logs(body: dict) -> None:
        loom.ingest(body.get("records", []), sources=["page"], channels=["ui", "network"])

    api_extra.add(app, library=library, live=live, **extra)
    log.debug("api.ready", port=port)
    app.mount("/", StaticFiles(directory=WEB, html=True, check_dir=False))
    return app
