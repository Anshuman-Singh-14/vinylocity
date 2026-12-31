"""Soulseek, through slskd: a separate program that the user can choose to add.

slskd only listens to this PC, with a new key each time. Nothing is shared unless the user picks
a folder for it.
"""

import ctypes
import hashlib
import json
import os
import re
import secrets as dice
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from ctypes import wintypes
from pathlib import Path, PureWindowsPath
from threading import Event, RLock, Thread

from vinylocity import secrets, tags
from vinylocity.library import Library, Refused

VERSION = "0.26.2"
DOWNLOAD = f"https://github.com/slskd/slskd/releases/download/{VERSION}/slskd-{VERSION}-win-x64.zip"
SHA256 = "ffe186ecbedce15bf19b6a690c6213c669f34acc793ef53aa92390a5cd9c48f0"
SIZE = 55_815_398
SEARCH_SECONDS = 12
GOOD = {".flac", ".wav", ".aif", ".aiff", ".ape", ".wv", ".alac"}


class _Job:
    """Windows closes the programs in a job when we end, even after a crash."""

    def __init__(self) -> None:
        k = ctypes.WinDLL("kernel32")
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self._k, self._handle = k, k.CreateJobObjectW(None, None)
        limits = (ctypes.c_byte * 144)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(self._handle, 9, limits, 144)

    def add(self, process: subprocess.Popen) -> None:
        self._k.AssignProcessToJobObject(self._handle, int(process._handle))


def group(responses: list[dict]) -> list[dict]:
    """Turn thousands of single files into folders, the most useful first."""
    folders = []
    for answer in responses:
        inside: dict[str, list[dict]] = {}
        for file in answer.get("files", []):
            path = PureWindowsPath(file["filename"].replace("/", "\\"))
            if path.suffix.lower() in tags.EXTENSIONS and not file.get("isLocked"):
                inside.setdefault(str(path.parent), []).append(file | {"name": path.name, "ext": path.suffix.lower()})
        for folder, files in inside.items():
            files.sort(key=lambda f: f["filename"])
            lossless = sum(f["ext"] in GOOD for f in files) / len(files)
            first = files[0]
            parts = PureWindowsPath(folder).parts
            name = parts[-1] if parts else folder
            if re.fullmatch(r"(cd|disc|disk)\s*\d+", name, re.I) and len(parts) > 1:
                name = f"{parts[-2]} · {name}"
            folders.append({
                "username": answer["username"], "folder": folder, "name": name,
                "files": [{"filename": f["filename"], "size": f["size"], "name": f["name"], "length": f.get("length")} for f in files],
                "size": sum(f["size"] for f in files), "lossless": lossless == 1,
                "format": ", ".join(sorted({f["ext"][1:].upper() for f in files})),
                "bit_depth": first.get("bitDepth"), "sample_rate": first.get("sampleRate"), "bitrate": first.get("bitRate"),
                "free": bool(answer.get("hasFreeUploadSlot")), "waiting": answer.get("queueLength", 0),
                "speed": answer.get("uploadSpeed", 0),
            })
    counts = sorted(len(f["files"]) for f in folders if len(f["files"]) > 3)
    usual = counts[len(counts) // 2] if counts else 1

    def score(folder: dict) -> float:
        complete = min(1.0, len(folder["files"]) / usual)
        return (3 * folder["lossless"] + 3 * complete + 2 * folder["free"] + min(1.0, folder["speed"] / 2_000_000)
                - min(1.5, folder["waiting"] / 50))

    return sorted(folders, key=score, reverse=True)[:500]


class Soulseek:
    def __init__(self, library: Library, copies, settings, folder: Path, loom, changed) -> None:
        self._library, self._copies, self._settings = library, copies, settings
        self._folder, self._loom, self._log, self._changed = folder, loom, loom.channel("downloads"), changed
        self._program = folder / f"slskd-{VERSION}"
        self._account = folder / "account.key"
        self._lock, self._stop = RLock(), Event()
        self._process: subprocess.Popen | None = None
        self._job: _Job | None = None
        self._url, self._key = "", ""
        self.installing: dict | None = None
        self.problem = ""
        self._server: dict = {}

    # Adding and removing it

    def state(self) -> dict:
        account = secrets.load(self._account)
        return {
            "installed": (self._program / "slskd.exe").is_file(), "installing": self.installing,
            "username": account["username"] if account else None, "share": account["share"] if account else None,
            "running": self._alive(), "online": bool(self._server.get("isLoggedIn")), "problem": self.problem, "size": SIZE,
        }

    def _news(self) -> None:
        self._changed("soulseek", self.state())

    def install(self) -> None:
        with self._lock:
            if self.installing or (self._program / "slskd.exe").is_file():
                return
            self.installing, self.problem = {"done": 0, "total": SIZE}, ""
        Thread(target=self._install, name="soulseek-install", daemon=True).start()

    def _install(self) -> None:
        part = self._folder / "slskd.zip.part"
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            with self._log.span("soulseek.install", "info", version=VERSION):
                check, shown = hashlib.sha256(), 0.0
                with urllib.request.urlopen(DOWNLOAD, timeout=30) as answer, part.open("wb") as file:
                    while piece := answer.read(256 * 1024):
                        file.write(piece)
                        check.update(piece)
                        self.installing["done"] += len(piece)
                        if self._stop.is_set() or self.installing["done"] > SIZE * 1.1:
                            raise OSError("The download was stopped.")
                        if time.monotonic() - shown > 0.3:
                            shown = time.monotonic()
                            self._news()
                if check.hexdigest() != SHA256:
                    raise OSError("The download isn't the file that was expected, so it wasn't used.")
                fresh = self._program.with_suffix(".new")
                shutil.rmtree(fresh, ignore_errors=True)
                with zipfile.ZipFile(part) as archive:
                    archive.extractall(fresh)
                fresh.rename(self._program)
        except Exception as error:
            self.problem = str(error) or "The download failed."
            self._log.error("soulseek.install_failed", exc=error)
        finally:
            part.unlink(missing_ok=True)
            self.installing = None
            self._news()

    def sign_in(self, username: str, password: str, share: str | None) -> None:
        """Save the account and start. "share" is a folder other people may download from, or None."""
        saved = secrets.load(self._account)
        password = password or (saved["password"] if saved and saved["username"] == username else "")
        if not username.strip() or not password:
            raise Refused("Fill in a username and a password.")
        if share and not Path(share).is_dir():
            raise Refused("That folder doesn't exist.")
        self.stop_program()
        secrets.save(self._account, {"username": username.strip(), "password": password, "share": share or None})
        self._log.info("soulseek.account_saved", sharing=bool(share))
        self.start_program()

    def sign_out(self) -> None:
        self.stop_program()
        self._account.unlink(missing_ok=True)
        self._news()

    # Running it

    def _alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start_program(self) -> None:
        with self._lock:
            account = secrets.load(self._account)
            if self._alive() or not account or not (self._program / "slskd.exe").is_file():
                return
            self._loom.add_secret(account["password"])
            with socket.socket() as free:
                free.bind(("127.0.0.1", 0))
                port = free.getsockname()[1]
            self._key = dice.token_urlsafe(32)
            self._loom.add_secret(self._key)
            self._url, self.problem = f"http://127.0.0.1:{port}/api/v0", ""
            data = self._folder / "data"
            for name in ("downloads", "incomplete"):
                (data / name).mkdir(parents=True, exist_ok=True)
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith("SLSKD_")} | {
                "SLSKD_APP_DIR": str(data), "SLSKD_HTTP_PORT": str(port), "SLSKD_HTTP_IP_ADDRESS": "127.0.0.1",
                "SLSKD_NO_HTTPS": "true", "SLSKD_HEADLESS": "true", "SLSKD_NO_VERSION_CHECK": "true", "SLSKD_NO_LOGO": "true",
                "SLSKD_USERNAME": "vinylocity", "SLSKD_PASSWORD": dice.token_urlsafe(24),
                "SLSKD_API_KEY": f"role=Administrator;cidr=127.0.0.1/32;{self._key}",
                "SLSKD_DOWNLOADS_DIR": str(data / "downloads"), "SLSKD_INCOMPLETE_DIR": str(data / "incomplete"),
                "SLSKD_SLSK_USERNAME": account["username"], "SLSKD_SLSK_PASSWORD": account["password"],
            }
            if account["share"]:
                env["SLSKD_SHARED_DIR"] = account["share"]
            self._process = subprocess.Popen(
                self._command(), cwd=self._program, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            self._job = self._job or _Job()
            self._job.add(self._process)
            self._log.info("soulseek.started", sharing=bool(account["share"]))
        self._news()

    def _command(self) -> list[str]:
        return [str(self._program / "slskd.exe")]

    def stop_program(self) -> None:
        with self._lock:
            if self._alive():
                self._process.terminate()
                self._process.wait(10)
            self._process, self._server = None, {}

    def start(self) -> None:
        self._library.db.run("UPDATE downloads SET state = 'waiting' WHERE state = 'adding'")
        self.start_program()
        Thread(target=self._follow, name="soulseek", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self.stop_program()

    def _ask(self, method: str, path: str, body=None, timeout: float = 15):
        if not self._alive():
            raise Refused("Soulseek isn't running.")
        data = None if body is None else json.dumps(body).encode()
        headers = {"X-API-Key": self._key, "Content-Type": "application/json"}
        try:
            with urllib.request.urlopen(urllib.request.Request(self._url + path, data, headers, method=method), timeout=timeout) as answer:
                text = answer.read()
                return json.loads(text) if text else None
        except urllib.error.HTTPError as error:
            message = error.read(300).decode("utf8", "replace").strip('"')
            self._log.warning("soulseek.refused", path=path.split("/")[1], status=error.code, reason=message)
            raise Refused(f"Soulseek said no: {message or error.code}") from None
        except (OSError, ValueError):
            raise Refused("Soulseek is still starting. Try again in a moment.") from None

    # Searching

    def search(self, text: str) -> list[dict]:
        if not self._server.get("isLoggedIn"):
            raise Refused("Soulseek isn't connected yet.")
        number = str(uuid.uuid4())
        with self._log.span("soulseek.search", "info") as result:
            self._ask("POST", "/searches", {"id": number, "searchText": text, "searchTimeout": SEARCH_SECONDS * 1000,
                                            "responseLimit": 250, "fileLimit": 10000, "filterResponses": True})
            end = time.monotonic() + SEARCH_SECONDS + 5
            while time.monotonic() < end and not self._ask("GET", f"/searches/{number}").get("isComplete"):
                time.sleep(0.4)
            found = group(self._ask("GET", f"/searches/{number}/responses") or [])
            result["folders"] = len(found)
        try:
            self._ask("DELETE", f"/searches/{number}")
        except Refused:
            pass
        return found

    # Downloading

    def download(self, username: str, folder: str, files: list[dict]) -> int:
        self._copies.home()  # there has to be a place for them
        files = [{"filename": str(f["filename"]), "size": int(f["size"])} for f in files]
        if not files:
            raise Refused("Choose at least one song.")
        self._ask("POST", f"/transfers/downloads/{urllib.parse.quote(username, safe='')}", files, timeout=60)
        new = self._library.db.run(
            "INSERT INTO downloads (username, folder, files, state, created_at) VALUES (?, ?, ?, 'waiting', ?)",
            username, folder, json.dumps(files), time.time())
        self._log.info("download.started", download=new, files=len(files))
        return new

    def downloads(self) -> list[dict]:
        rows = self._library.db.all("SELECT * FROM downloads ORDER BY id DESC LIMIT 100")
        return [self._shown(row, self._transfers.get(row["username"], {})) for row in rows]

    _transfers: dict[str, dict[str, dict]] = {}

    @staticmethod
    def _shown(row: dict, transfers: dict[str, dict]) -> dict:
        files = json.loads(row["files"])
        total = sum(f["size"] for f in files) or 1
        states = [transfers.get(f["filename"], {}) for f in files]
        done = total if row["state"] in ("done", "adding") else sum(t.get("bytesTransferred", 0) for t in states)
        return {
            "id": row["id"], "username": row["username"], "name": PureWindowsPath(row["folder"]).name or row["folder"],
            "files": len(files), "size": total, "done": min(1.0, done / total), "state": row["state"], "message": row["message"],
            "speed": sum(t.get("averageSpeed", 0) for t in states if "InProgress" in str(t.get("state", ""))),
        }

    def cancel(self, number: int) -> None:
        row = self._library.db.one("SELECT * FROM downloads WHERE id = ?", number)
        if not row:
            return
        if row["state"] == "waiting":
            known = self._transfers.get(row["username"], {})
            for file in json.loads(row["files"]):
                if (transfer := known.get(file["filename"])) and "Completed" not in str(transfer.get("state")):
                    try:
                        self._ask("DELETE", f"/transfers/downloads/{urllib.parse.quote(row['username'], safe='')}/{transfer['id']}?remove=true")
                    except Refused:
                        pass
        self._library.db.run("DELETE FROM downloads WHERE id = ?", number)
        self._changed("downloads", self.downloads())

    def _follow(self) -> None:
        """Watches the connection and the downloads, and brings finished ones into the library."""
        last = None
        while not self._stop.wait(1.5):
            try:
                if not self._alive():
                    if self._process is not None:
                        self.problem = "Soulseek stopped by itself. Sign in again to restart it."
                        self._log.error("soulseek.stopped", code=self._process.returncode)
                        self._process, self._server = None, {}
                        self._news()
                    continue
                server = self._ask("GET", "/server")
                if server.get("isLoggedIn") != self._server.get("isLoggedIn"):
                    self._server = server
                    self._log.info("soulseek.connection", online=bool(server.get("isLoggedIn")), state=str(server.get("state")))
                    self._news()
                self._server = server
                waiting = self._library.db.all("SELECT * FROM downloads WHERE state = 'waiting'")
                if waiting:
                    self._transfers = {
                        user["username"]: {f["filename"]: f for folder in user["directories"] for f in folder["files"]}
                        for user in self._ask("GET", "/transfers/downloads") or []
                    }
                    for row in waiting:
                        self._check(row)
                if (shown := self.downloads()) != last:
                    last = shown
                    self._changed("downloads", shown)
            except Refused:
                continue  # still starting
            except Exception as error:
                self._log.error("soulseek.follow_failed", exc=error)

    def _check(self, row: dict) -> None:
        known, files = self._transfers.get(row["username"], {}), json.loads(row["files"])
        states = [str(known.get(f["filename"], {}).get("state", "")) for f in files]
        if not all("Completed" in state for state in states):
            if not any(states) and time.time() - row["created_at"] > 120:
                self._finish(row, "failed", "Soulseek doesn't know this download any more. Search for it again.")
            return
        good = [f for f, state in zip(files, states) if "Succeeded" in state]
        self._library.db.run("UPDATE downloads SET state = 'adding' WHERE id = ?", row["id"])
        self._notes: list[str] = []
        added = sum(self._bring_in(file) for file in good)
        if added == len(files):
            self._finish(row, "done", " ".join(dict.fromkeys(self._notes)))
        else:
            self._finish(row, "failed" if not added else "partly", f"{len(files) - added} of {len(files)} songs didn't arrive.")

    def _finish(self, row: dict, state: str, message: str) -> None:
        self._library.db.run("UPDATE downloads SET state = ?, message = ? WHERE id = ?", state, message, row["id"])
        self._log.info("download.finished", download=row["id"], state=state)
        self._changed("library", None)

    def _note(self, path: Path) -> None:
        """Say so when the song was here already, or the user looks for a new one in vain."""
        db, home = self._library.db, self._library.home()
        song = db.one("SELECT t.id, t.key, t.title FROM files f JOIN tracks t ON t.id = f.track_id"
                      " WHERE f.source_id = ? AND f.path = ?", home["id"], str(path.relative_to(home["path"])))
        if not song:
            return
        files = len(self._library.copies(song["id"]))
        name = song["key"].split("|len:")[0]
        others = db.one("SELECT COUNT(DISTINCT t.id) n FROM tracks t JOIN files f ON f.track_id = t.id"
                        " WHERE t.id != ? AND (t.key = ? OR substr(t.key, 1, ?) = ?)", song["id"], name, len(name) + 5, f"{name}|len:")
        if files > 1:
            self._notes.append(f"You already had {song['title']}. It has {files} files now.")
        elif others["n"]:
            self._notes.append(f"This {song['title']} is a different recording from the one you had, so both are listed.")

    def _bring_in(self, file: dict) -> bool:
        """Move one finished file into the home folder. It is in the library right after that."""
        folder = self._folder / "data" / "downloads"
        remote = PureWindowsPath(file["filename"].replace("/", "\\"))
        found = [p for p in folder.rglob("*") if p.is_file() and p.stat().st_size == file["size"] and p.suffix.lower() == remote.suffix.lower()]
        same = [p for p in found if p.name == remote.name]
        path = next(iter(same or found), None)
        if path is None:
            self._log.warning("download.not_found", file=remote.name)
            return False
        try:
            facts = tags.read(str(path), str(self._library.db_folder / "covers"))
            if not facts["album"]:  # the name of the folder says more than nothing
                facts["album"], facts["album_artist"] = remote.parent.name, facts["album_artist"] or facts["artist"]
            self._note(self._copies.bring_in(path, facts))
            path.unlink()
            if path.parent != folder and not any(path.parent.iterdir()):
                path.parent.rmdir()
            return True
        except Exception as error:
            self._log.error("download.not_added", file=remote.name, exc=error)
            return False
