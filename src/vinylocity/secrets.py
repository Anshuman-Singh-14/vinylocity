"""Keeps passwords and keys so that only this Windows user can read them."""

import ctypes
import json
from ctypes import wintypes
from pathlib import Path


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _windows(call: str, data: bytes) -> bytes:
    given = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    if not getattr(ctypes.windll.crypt32, call)(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError("Windows couldn't open the saved password")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def save(path: Path, values: dict) -> None:
    path.write_bytes(_windows("CryptProtectData", json.dumps(values).encode()))


def load(path: Path) -> dict | None:
    """None if nothing was saved, or if it belongs to another user or PC."""
    try:
        return json.loads(_windows("CryptUnprotectData", path.read_bytes()))
    except (OSError, ValueError):
        return None
