"""Which drive is which, even after Windows gives it another letter."""

import ctypes
import os
import string
from ctypes import wintypes
from pathlib import Path

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.DeviceIoControl.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
]
REMOVABLE, USB = 2, 7
QUERY_STORAGE = 0x2D1400
BUS_TYPE_AT = 28  # where STORAGE_DEVICE_DESCRIPTOR keeps the kind of connection

# Without this, Windows may show "There is no disk in the drive".
kernel32.SetErrorMode(1)


def serial(root: str) -> int:
    """The number a drive got when it was formatted. 0 if there is no such drive."""
    number = wintypes.DWORD()
    ok = kernel32.GetVolumeInformationW(root, None, 0, ctypes.byref(number), None, None, None, 0)
    return number.value if ok else 0


def is_external(root: str) -> bool:
    """Whether a drive can be unplugged. A USB hard disk calls itself fixed, so ask how it's connected."""
    if kernel32.GetDriveTypeW(root) == REMOVABLE:
        return True
    handle = kernel32.CreateFileW(f"\\\\.\\{root[:2]}", 0, 3, None, 3, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        query, answer, size = (ctypes.c_byte * 12)(), (ctypes.c_byte * 1024)(), wintypes.DWORD()
        ok = kernel32.DeviceIoControl(
            handle, QUERY_STORAGE, query, 12, answer, 1024, ctypes.byref(size), None
        )
        return bool(ok) and int.from_bytes(bytes(answer[BUS_TYPE_AT : BUS_TYPE_AT + 4]), "little") == USB
    finally:
        kernel32.CloseHandle(handle)


def letters() -> int:
    """Changes when a drive is plugged in or out. Doesn't wake up sleeping drives."""
    return kernel32.GetLogicalDrives()


def locate(path: str, wanted: int) -> Path | None:
    """Where a folder is now, or None while its drive is away."""
    drive, rest = os.path.splitdrive(path)
    if not wanted or len(drive) != 2:  # a network folder
        return Path(path) if os.path.isdir(path) else None
    mask = letters()
    present = [f"{letter}:" for bit, letter in enumerate(string.ascii_uppercase) if mask >> bit & 1]
    for candidate in sorted(present, key=lambda letter: letter != drive.upper()):
        if serial(candidate + "\\") == wanted and os.path.isdir(candidate + rest):
            return Path(candidate + rest)
    return None
