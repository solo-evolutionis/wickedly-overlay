from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
import urllib.request

import uvicorn

from .api import create_app
from .settings import AppSettings


RESTART_CODE = 75  # start.pyw starts the app again after this exit code
STOP_SECONDS = 10


def main(port: int = 8765, open_window: bool = False) -> None:
    address = f"http://127.0.0.1:{port}"  # never a network address: the app has no login
    if open_window and is_running(address):
        if not show_running_app(address):
            tell(f"The app already runs without a window, at {address}. Stop it first.")
        return

    settings = AppSettings.from_env()
    window = None
    if open_window:
        from . import overlay  # needs Windows
        from .window import AppWindow, can_open

        if not can_open():
            tell("Wickedly Overlay needs Microsoft WebView2 for its window. Run install.ps1 again to install it.")
            return
        window = AppWindow(address, settings.data_root / "window")
        overlay.draw_in_window = window.draw
    wants_restart = threading.Event()

    def restart() -> None:
        wants_restart.set()
        if window:
            window.quit()
        else:
            server.should_exit = True

    app = create_app(
        settings,
        follow_game=True,
        overlay_address=address,
        restart=restart if os.getenv("WICKED_APP_RESTARTS") else None,
        show_window=window.show if window else None,
    )
    server = uvicorn.Server(uvicorn.Config(app, port=port, access_log=False, timeout_graceful_shutdown=5))
    if window:
        thread = threading.Thread(target=server.run, name="server", daemon=True)
        thread.start()
        if not has_started(server, thread):
            sys.exit(1)
        window.run()
        server.should_exit = True
        thread.join(STOP_SECONDS)
    else:
        server.run()
    if wants_restart.is_set():
        sys.exit(RESTART_CODE)


def has_started(server: uvicorn.Server, thread: threading.Thread) -> bool:
    while not server.started:
        if not thread.is_alive():
            return False
        time.sleep(0.05)
    return True


def is_running(address: str) -> bool:
    try:
        with urllib.request.urlopen(f"{address}/api/health", timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def show_running_app(address: str) -> bool:
    try:
        with urllib.request.urlopen(f"{address}/api/app/show", data=b"", timeout=5) as response:
            return response.status == 200
    except OSError:
        return False


def tell(message: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, message, "Wickedly Overlay", 0x40)


if __name__ == "__main__":
    main()
