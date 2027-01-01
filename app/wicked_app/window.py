from __future__ import annotations

import ctypes
import threading
import winreg
from pathlib import Path

import pystray
import webview
from PIL import Image

from .card_drawer import CardDrawer


ICON = Path(__file__).with_name("app.ico")
WEBVIEW2_KEY = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_PLACES = (
    (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{WEBVIEW2_KEY}"),
    (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{WEBVIEW2_KEY}"),
    (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\{WEBVIEW2_KEY}"),
)


def can_open() -> bool:
    """Windows draws the pages with WebView2. Nearly every PC has it."""
    for root, path in WEBVIEW2_PLACES:
        try:
            with winreg.OpenKey(root, path) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


class AppWindow:
    """The window of the app. Closing it leaves the app in the tray, so the cards over the game keep working."""

    def __init__(self, address: str, storage: Path) -> None:
        self._storage = storage
        self._is_quitting = False
        self._has_explained = False
        self._window = webview.create_window(
            "Wickedly Overlay", address, width=1360, height=860, min_size=(420, 480), background_color="#0B0D10", text_select=True, zoomable=True
        )
        self._window.events.closing += self._closing
        self.draw = CardDrawer(self._window).draw
        self._tray = pystray.Icon(
            "wicked",
            Image.open(ICON),
            "Wickedly Overlay",
            pystray.Menu(pystray.MenuItem("Open", self.show, default=True), pystray.MenuItem("Quit", self.quit)),
        )

    def run(self) -> None:
        """Returns when the user quits. Windows needs this on the main thread."""
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WickedlyOverlay")  # its own button in the taskbar
        self._tray.run_detached()
        try:
            webview.start(gui="edgechromium", private_mode=False, storage_path=str(self._storage), icon=str(ICON))
        finally:
            self._tray.stop()

    def show(self) -> None:
        self._window.show()
        self._window.restore()

    def quit(self) -> None:
        self._is_quitting = True
        self._window.destroy()

    def _closing(self) -> bool:
        if self._is_quitting:
            return True
        threading.Thread(target=self._hide, daemon=True).start()  # the window cannot hide itself while it handles the click
        return False

    def _hide(self) -> None:
        self._window.hide()
        if not self._has_explained:
            self._has_explained = True
            self._tray.notify("The cards over the game keep working. Quit from this icon.", "Wickedly Overlay is still running")
