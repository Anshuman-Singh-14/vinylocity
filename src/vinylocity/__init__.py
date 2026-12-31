"""A fast music player for Windows."""

NAME = "Vinylocity"  # the only place the name is shown from, on the Python side
VERSION = "0.2.0"


def built() -> str:
    """When this program was made, such as "29 Dec 2026, 22:10". tools/build.py writes it down."""
    from pathlib import Path

    note = Path(__file__).with_name("built.txt")
    return note.read_text("utf8").strip() if note.exists() else "development"
