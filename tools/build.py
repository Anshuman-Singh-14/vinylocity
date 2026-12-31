"""Makes the app for Windows: python tools/build.py [--installer]

Build the page first (npm run build), and get the engine (tools/get_engine.py). The result is dist/app.
"""

import os
import re
import shutil
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).parents[1]
BUILD, DIST = ROOT / "build", ROOT / "dist"
ENGINE = ROOT / "src" / "vinylocity" / "engine"
# Only used while building or testing
NOT_INSIDE = {"vinylocity", "pip", "pytest", "pluggy", "iniconfig", "pygments", "hatchling", "pathspec", "trove-classifiers",
              "altgraph", "pefile", "pywin32-ctypes", "tomlkit", "httpx", "httpx2", "httpcore", "httpcore2", "truststore"}
SPEC = """
from PyInstaller.utils.hooks import collect_all, collect_submodules
ROOT = {root!r}
datas = [(ROOT + "/build/built.txt", "vinylocity"), (ROOT + "/src/vinylocity/web", "vinylocity/web"),
         (ROOT + "/build/licences", "licences"), (ROOT + "/LICENSE", ".")] + {engine!r}
binaries, hidden = [], ['mpv', 'soundfile', 'send2trash', 'uvicorn.lifespan.on', 'uvicorn.protocols.websockets.websockets_impl']
hidden += collect_submodules("uvicorn") + collect_submodules("vinylocity") + collect_submodules("mutagen")
for name in ('webview', 'frostpane', 'logloom', 'soundfile', '_soundfile_data'):
    try:
        d, b, h = collect_all(name)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
a = Analysis([ROOT + "/build/start.py"], pathex=[ROOT + "/src"], datas=datas, binaries=binaries,
             hiddenimports=hidden, excludes=["tkinter", "pytest", "PyQt5", "PySide6", "matplotlib"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Vinylocity", console=False, icon=ROOT + "/build/app.ico")
COLLECT(exe, a.binaries, a.datas, name="app")
"""


def licences(folder: Path) -> None:
    """The licence texts of everything inside the programs, which has to travel with them."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for package in metadata.distributions():
        name = package.metadata["Name"]
        if name.lower() in NOT_INSIDE:
            continue
        texts = [f for f in package.files or [] if re.search(r"(licen[cs]e|copying|notice|authors)", f.name, re.I) and f.suffix not in (".py", ".pyc")]
        parts = [f"{name} {package.version}\nLicence: {package.metadata.get('License-Expression') or package.metadata.get('License') or 'see below'}\n{package.metadata.get('Home-page') or ''}"]
        parts += [Path(package.locate_file(f)).read_text("utf8", "replace") for f in texts if Path(package.locate_file(f)).is_file()]
        (folder / f"{name}.txt").write_text("\n\n".join(parts), "utf8")
    for name in ("react", "react-dom", "scheduler"):
        shutil.copy(ROOT / "frontend" / "node_modules" / name / "LICENSE", folder / f"{name}.txt")
    shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python.txt")


def main() -> None:
    if not (ROOT / "src" / "vinylocity" / "web" / "index.html").exists():
        sys.exit("The page is missing. Run npm ci and npm run build in frontend first.")
    if not (ENGINE / "libmpv-2.dll").exists():
        sys.exit("The engine is missing. Run tools/get_engine.py first.")
    BUILD.mkdir(exist_ok=True)
    (BUILD / "built.txt").write_text(time.strftime("%d %b %Y, %H:%M"), "utf8")
    licences(BUILD / "licences")
    subprocess.run([sys.executable, ROOT / "tools" / "make_icon.py", BUILD / "app.ico"], check=True)
    (BUILD / "start.py").write_text(
        "import multiprocessing\n\nif __name__ == '__main__':\n    multiprocessing.freeze_support()\n"
        "    from vinylocity.__main__ import main\n\n    main()\n")
    spec = BUILD / "app.spec"
    spec.write_text(SPEC.format(root=ROOT.as_posix(), engine=[(str(p), "engine") for p in ENGINE.glob("*")]), "utf8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "ERROR", "--distpath", DIST, "--workpath", BUILD / "work", spec], check=True)
    if "--installer" in sys.argv:
        places = [shutil.which("ISCC"), Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Inno Setup 7" / "ISCC.exe"]
        compiler = next((p for p in places if p and Path(p).exists()), None)
        if not compiler:
            sys.exit("Inno Setup is missing: winget install JRSoftware.InnoSetup.7 --scope user")
        subprocess.run([compiler, "/Q", ROOT / "tools" / "installer.iss"], check=True)


if __name__ == "__main__":
    main()
