"""Run the app: python -m vinylocity"""

import ctypes
import logging
import multiprocessing
import os
import socket
import sys
import time
from pathlib import Path
from threading import Thread

STARTED = time.perf_counter()


def data_folder() -> Path:
    """%LOCALAPPDATA%\\Vinylocity, unless VINYLOCITY_DATA_DIR says otherwise (for development)."""
    custom = os.environ.get("VINYLOCITY_DATA_DIR")
    return Path(custom) if custom else Path(os.environ["LOCALAPPDATA"]) / "Vinylocity"


def stop(message: str) -> None:
    """Say why the app can't start. Without a console, that needs a message box."""
    if sys.stderr is None or getattr(sys, "frozen", False):
        ctypes.windll.user32.MessageBoxW(None, message, "Vinylocity", 0x10)
        sys.exit(1)
    sys.exit(message)


class App:
    """All the parts, joined together."""

    def __init__(self, folder: Path, port: int, audio: str | None = None) -> None:
        from logloom import StdlibHandler, VitalsSampler, setup

        from vinylocity.api import Live, create_app
        from vinylocity.copies import Copies
        from vinylocity.db import Database
        from vinylocity.editing import Editor
        from vinylocity.equaliser import Headphones
        from vinylocity.library import Library
        from vinylocity.online import Online
        from vinylocity.organise import Organiser
        from vinylocity.player import Player
        from vinylocity.recommend import Recommender, Smart
        from vinylocity.scanner import Scanner
        from vinylocity.settings import Settings
        from vinylocity.soulseek import Soulseek
        from vinylocity.sound import Listener
        from vinylocity.visual import Visuals

        folder.mkdir(parents=True, exist_ok=True)
        self.loom = setup("app", levels=os.environ.get("LOG_LEVEL", "info"), directory=str(folder / "logs"))
        logging.getLogger().addHandler(StdlibHandler(self.loom))
        for noisy in ("watchdog", "PIL", "asyncio"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        VitalsSampler(self.loom).start()
        channel = self.loom.channel
        self.live, self.db = Live(), Database(folder / "library.db")
        self.settings, self.library = Settings(folder / "settings.json"), Library(self.db)
        self.library.db_folder = folder
        self.player = None

        def changed(kind: str) -> None:
            if kind == "library" and self.player:
                self.player.refresh()
            progress = {"scan": self.scanner.progress, "listening": self.listener.progress if self.listener else None}
            self.live.send(kind, progress.get(kind))

        self.listener = None

        self.scanner = Scanner(self.library, folder / "covers", channel("library"), changed)
        self.player = Player(self.library, self.settings, folder / "queue.json", channel("playback"),
                             lambda: self.player and self.live.send("player", self.player.state()), audio)
        self.copies = Copies(self.library, self.scanner, self.settings, channel("library"),
                             lambda progress: (self.live.send("copies", progress), self.live.send("library")))
        self.listener = Listener(self.library, self.settings, channel("listening"), changed)
        organiser = Organiser(self.library, self.scanner, self.copies, self.settings, channel("library"), changed)
        recommender = Recommender(self.library, self.settings)
        self.player.similar = recommender.carry_on
        self.soulseek = Soulseek(self.library, self.copies, self.settings, folder / "soulseek", self.loom, self.live.send)

        self.visuals = Visuals(self.library, self.player, channel("visuals"))

        def after_scan(source: int) -> None:
            organiser.after_scan(source)
            self.listener.wake()

        self.scanner.after = after_scan
        extra = {
            "organiser": organiser, "listener": self.listener, "recommender": recommender, "soulseek": self.soulseek,
            "editor": Editor(self.library, self.scanner, folder / "covers", channel("library"), changed),
            "online": Online(self.library, self.settings, channel("network")), "smart": Smart(self.library),
            "headphones": Headphones(folder, channel("network")), "visuals": self.visuals,
        }
        self.api = create_app(self.library, self.scanner, self.player, self.copies, self.settings,
                              self.live, self.loom, folder / "covers", port, extra)
        self.scanner.start()
        self.scanner.ask()
        self.listener.start()
        self.soulseek.start()

    def close(self) -> None:
        self.scanner.stop()
        self.listener.stop()
        self.soulseek.stop()
        self.visuals.stop()
        self.player.close()
        self.db.close()


def main() -> None:
    from vinylocity import single_copy
    from vinylocity.api import HOST, WEB
    from vinylocity.engine import NoEngine

    if not (WEB / "index.html").exists():
        stop('The page is not built yet. Run "npm install" and "npm run build" in frontend.')
    folder = data_folder()
    try:
        only_copy = single_copy.lock(folder / "running.lock")
    except single_copy.AlreadyRunning:
        stop("Vinylocity is already running.")

    listener = socket.socket()  # Windows picks a free port, and we hold on to it
    listener.bind((HOST, int(os.environ.get("VINYLOCITY_PORT", 0))))
    port = listener.getsockname()[1]
    with only_copy:
        try:
            app = App(folder, port)
        except NoEngine as problem:
            stop(str(problem))
        import uvicorn

        server = uvicorn.Server(uvicorn.Config(app.api, log_level="warning", log_config=None))
        Thread(target=server.run, kwargs={"sockets": [listener]}, name="server", daemon=True).start()
        while not server.started:
            time.sleep(0.01)
        log = app.loom.channel("app")
        log.info("app.ready", ms=round((time.perf_counter() - STARTED) * 1000), port=port)
        try:
            if "--no-window" in sys.argv:  # for development, in a browser
                print(f"http://{HOST}:{port}", flush=True)
                while True:
                    time.sleep(1)
            from vinylocity.desktop import run_window

            run_window(f"http://{HOST}:{port}", app.settings, log)
        except KeyboardInterrupt:
            pass
        finally:
            app.close()
            log.info("app.closed")
            server.should_exit = True


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
