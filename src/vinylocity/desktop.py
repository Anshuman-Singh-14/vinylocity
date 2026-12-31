"""The window, with Frostpane's glass."""

import webview
from frostpane.pywebview import Glass

from vinylocity import NAME, win32


class WindowButtons:
    """The page draws its own title bar and calls these. pywebview shows public names only."""

    def __init__(self) -> None:
        self._window: webview.Window | None = None
        self._maximized = False
        self._full = False
        self._before: tuple | None = None  # the window as it was before fullscreen
        self._big: tuple[int, int] | None = None  # the size to go back to from the mini player

    def minimize(self) -> None:
        self._window.minimize()

    def toggle_maximize(self) -> None:
        self._window.restore() if self._maximized else self._window.maximize()

    def mini(self) -> None:
        """Switch between the whole app and a small player that stays on top."""
        window = self._window
        if self._big:
            window.on_top = False
            window.resize(*self._big)
            self._big = None
        else:
            if self._maximized:
                window.restore()
            self._big = (window.width, window.height)
            window.resize(520, 150)
            window.on_top = True

    def fullscreen(self, on: bool) -> None:
        """Cover the whole screen, or go back to the window as it was."""
        if bool(on) == self._full:
            return
        self._full = bool(on)
        handle = self._window.native.Handle.ToInt64()
        # pywebview's own fullscreen keeps the window's old corner, so part of it ends up off the screen.
        if on:
            self._before = win32.cover_screen(handle)
        else:
            win32.uncover(handle, self._before)

    def idle(self) -> float:
        """Seconds since the user touched the PC, or -1 while another program is in front."""
        return win32.idle_seconds() if win32.in_front(self._window.native.Handle.ToInt64()) else -1

    def close(self) -> None:
        self._window.destroy()

    def choose_folder(self) -> str | None:
        chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return chosen[0] if chosen else None


def run_window(url: str, settings, log, name: str = NAME) -> None:
    """Returns when the user closes the window."""
    buttons = WindowButtons()
    window = webview.create_window(
        name, url, js_api=buttons, width=1280, height=820, min_size=(480, 150),
        background_color="#0c0b10",
    )
    buttons._window = window
    window.events.maximized += lambda: setattr(buttons, "_maximized", True)
    window.events.restored += lambda: setattr(buttons, "_maximized", False)
    glass = Glass(window, blur=settings["blur"], on=settings["glass"], title_bar=False,
                  light="#0c0b10", dark="#0c0b10")
    last = {"glass": settings["glass"], "blur": settings["blur"]}

    def change(values: dict) -> None:
        now = {"glass": values["glass"], "blur": values["blur"]}
        if now != last:
            last.update(now)
            glass.change(int(now["blur"])) if now["glass"] else glass.off()

    settings.listeners.append(change)
    log.info("window.open", url=url)
    webview.start(private_mode=True)
