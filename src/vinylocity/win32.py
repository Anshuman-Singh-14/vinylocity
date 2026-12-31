"""The few things asked from Windows directly."""

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
kernel32 = ctypes.WinDLL("kernel32")

STYLE = -16
FRAME = 0x00C00000 | 0x00040000  # caption and resizable edge
RESTORE, MAXIMIZED = 9, 3
FRAME_CHANGED, NO_ZORDER, NO_MOVE, NO_SIZE = 0x20, 0x4, 0x2, 0x1
CORNERS, SQUARE, NORMAL = 33, 1, 0


class Placement(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("show", wintypes.UINT),
                ("minimum", wintypes.POINT), ("maximum", wintypes.POINT), ("normal", wintypes.RECT)]


class Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("whole", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


class LastInput(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("time", wintypes.DWORD)]


user32.GetForegroundWindow.restype = wintypes.HWND
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(Monitor)]
user32.GetWindowPlacement.argtypes = user32.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(Placement)]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]


def _corners(window: int, kind: int) -> None:
    dwmapi.DwmSetWindowAttribute(window, CORNERS, ctypes.byref(ctypes.c_int(kind)), 4)


def cover_screen(window: int) -> tuple[Placement, int]:
    """Fill the screen the window is on. Returns what uncover() needs to undo it."""
    placement = Placement(ctypes.sizeof(Placement))
    user32.GetWindowPlacement(window, ctypes.byref(placement))
    if placement.show == MAXIMIZED:
        user32.ShowWindow(window, RESTORE)
    style = user32.GetWindowLongPtrW(window, STYLE)
    monitor = Monitor(ctypes.sizeof(Monitor))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(window, 2), ctypes.byref(monitor))
    area = monitor.whole
    user32.SetWindowLongPtrW(window, STYLE, style & ~FRAME)
    _corners(window, SQUARE)
    user32.SetWindowPos(window, None, area.left, area.top, area.right - area.left, area.bottom - area.top,
                        FRAME_CHANGED | NO_ZORDER)
    return placement, style


def uncover(window: int, before: tuple[Placement, int]) -> None:
    placement, style = before
    user32.SetWindowLongPtrW(window, STYLE, style)
    _corners(window, NORMAL)
    user32.SetWindowPlacement(window, ctypes.byref(placement))
    user32.SetWindowPos(window, None, 0, 0, 0, 0, FRAME_CHANGED | NO_ZORDER | NO_MOVE | NO_SIZE)


def in_front(window: int) -> bool:
    return user32.GetForegroundWindow() == window


def idle_seconds() -> float:
    """How long nobody has touched the mouse or keyboard."""
    last = LastInput(ctypes.sizeof(LastInput), 0)
    if not user32.GetLastInputInfo(ctypes.byref(last)):
        return 0
    return ((kernel32.GetTickCount() - last.time) & 0xFFFFFFFF) / 1000
