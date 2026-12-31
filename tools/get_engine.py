"""Downloads mpv, the engine that does the playing, and checks it: python tools/get_engine.py

It is 32 MB and goes into src/vinylocity/engine, which git ignores.
"""

import hashlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

BUILD, NAME = "2026-12-28-ec8b33a694", "mpv-dev-x86_64-20261228-git-ec8b33a694.7z"
URL = f"https://github.com/zhongfly/mpv-winbuild/releases/download/{BUILD}/{NAME}"
SHA256 = "dc3d2b71e8e854aa7f9b63f773145100dc62270824e915bda7300ef4e148f643"
SOURCE = f"""\
libmpv-2.dll is mpv, with FFmpeg and other free libraries inside. Together they are under the GNU GPL.
It was not changed. This is what it was made from:

mpv      https://github.com/mpv-player/mpv/commit/ec8b33a694830f50e9eb77e98de522963db94eb4
FFmpeg   https://github.com/FFmpeg/FFmpeg/commit/d65878e7c
Recipe   https://github.com/zhongfly/mpv-winbuild and https://github.com/shinchiro/mpv-winbuild-cmake
Build    https://github.com/zhongfly/mpv-winbuild/actions/runs/52290477084
File     {URL}
"""
TARGET = Path(__file__).parents[1] / "src" / "vinylocity" / "engine"


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / NAME
        print(f"Downloading {URL}")
        with urllib.request.urlopen(URL) as answer, archive.open("wb") as file:
            shutil.copyfileobj(answer, file)
        with archive.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != SHA256:
                sys.exit("That isn't the file that was expected, so it wasn't used.")
        # Windows' own tar can open 7z files.
        subprocess.run([r"C:\Windows\System32\tar.exe", "-xf", str(archive), "-C", folder, "libmpv-2.dll"], check=True)
        TARGET.mkdir(exist_ok=True)
        shutil.move(Path(folder) / "libmpv-2.dll", TARGET / "libmpv-2.dll")
    (TARGET / "SOURCE.txt").write_text(SOURCE)
    print(f"Saved in {TARGET}")


if __name__ == "__main__":
    main()
