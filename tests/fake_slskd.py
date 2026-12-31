"""Stands in for slskd in the tests: the same addresses and shapes, without a network."""

import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

songs = Path(sys.argv[1])  # what "the other user" has
downloads = Path(os.environ["SLSKD_DOWNLOADS_DIR"])
key = os.environ["SLSKD_API_KEY"].split(";")[-1]
assert os.environ["SLSKD_HTTP_IP_ADDRESS"] == "127.0.0.1"
remote = lambda f: "@@abc\\Music\\Nova - Far Away\\" + f.name
transfers, polls = {}, {"n": 0}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_): ...

    def answer(self, status, body=None):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b"" if body is None else json.dumps(body).encode())

    def go(self):
        if self.headers["X-API-Key"] != key:
            return self.answer(401)
        path = urllib.parse.unquote(self.path.removeprefix("/api/v0"))
        size = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(size)) if size else None
        files = sorted(songs.glob("*.flac"))
        if path == "/server":
            return self.answer(200, {"state": "Connected, LoggedIn", "isLoggedIn": True, "sharing": os.environ.get("SLSKD_SHARED_DIR")})
        if path == "/searches":
            return self.answer(200, {"id": body["id"]})
        if path.endswith("/responses"):
            mp3 = [{"filename": f"m\\Nova Far Away mp3\\{n}.mp3", "size": 5, "isLocked": False} for n in (1, 2)]
            flac = [{"filename": remote(f), "size": f.stat().st_size, "isLocked": False, "bitDepth": 16, "sampleRate": 44100} for f in files]
            extra = [{"filename": "@@abc\\Music\\Nova - Far Away\\cover.jpg", "size": 9, "isLocked": False}]
            return self.answer(200, [
                {"username": "low", "files": mp3, "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 100},
                {"username": "a b/c", "files": flac + extra, "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 900000}])
        if path.startswith("/searches/"):
            return self.answer(200, {"isComplete": True}) if self.command == "GET" else self.answer(204)
        if path == "/transfers/downloads":
            polls["n"] += 1
            ready = polls["n"] > 1
            for name in transfers.values() if ready else []:
                for f in name:
                    original = next(o for o in files if remote(o) == f["filename"])
                    if not f.get("sent"):
                        (downloads / "Nova - Far Away").mkdir(exist_ok=True)
                        (downloads / "Nova - Far Away" / original.name).write_bytes(original.read_bytes())
                        f.update(sent=True, state="Completed, Succeeded", bytesTransferred=f["size"])
            return self.answer(200, [{"username": u, "directories": [{"directory": "x", "files": fs}]} for u, fs in transfers.items()])
        if path.startswith("/transfers/downloads/") and self.command == "POST":
            transfers[path.removeprefix("/transfers/downloads/")] = [f | {"id": str(i), "state": "InProgress", "bytesTransferred": 1, "averageSpeed": 5.0} for i, f in enumerate(body)]
            return self.answer(201, {"enqueued": [], "failed": []})
        self.answer(404)

    do_GET = do_POST = do_DELETE = go


HTTPServer(("127.0.0.1", int(os.environ["SLSKD_HTTP_PORT"])), Handler).serve_forever()
