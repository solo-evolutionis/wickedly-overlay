from __future__ import annotations

import base64
import io
import json
import threading
import time
from typing import Any, Callable

import webview
from PIL import Image


NO_PARENT = -3  # HWND_MESSAGE: Windows never shows it, so it takes no focus and no place in the taskbar
OFF_THE_SCREEN = -32000
STEP_SECONDS = 10
DRAW_SECONDS = 10


class CardDrawer:
    """Draws pages of the app as pictures, in a WebView2 that stays open. Starting Edge for each card takes six times as long."""

    def __init__(self, window: webview.Window) -> None:
        self._window = window
        self._lock = threading.Lock()  # the pickup card, the shop list and the item card draw on their own threads
        self._view: Any = None

    def draw(self, address: str, scale: float, width: int, height: int) -> Image.Image:
        with self._lock:
            try:
                if self._view is None:
                    self._open()
                return self._draw(address, scale, width, height)
            except Exception:
                self._view = None  # the next card starts with a new one
                raise

    def _open(self) -> None:
        if not self._window.events.loaded.wait(STEP_SECONDS):
            raise TimeoutError("The window of the app did not open")
        from System import Action, IntPtr  # these exist once the window is open
        from System.Drawing import Rectangle

        main_view = self._window.native.webview
        self._view = self._run(lambda: main_view.CoreWebView2.Environment.CreateCoreWebView2ControllerAsync(IntPtr(NO_PARENT)))
        self._window.native.Invoke(Action(lambda: setattr(self._view, "Bounds", Rectangle(OFF_THE_SCREEN, OFF_THE_SCREEN, 1, 1))))
        self._call("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
        self._call("Emulation.setFocusEmulationEnabled", enabled=True)

    def _draw(self, address: str, scale: float, width: int, height: int) -> Image.Image:
        self._call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=scale, mobile=False)
        self._call("Page.navigate", url=address)
        # The page before this one can have the same address, so the mark is removed when it is found.
        is_drawn = f"location.href === {json.dumps(address)} && 'drawn' in document.documentElement.dataset && delete document.documentElement.dataset.drawn"
        end = time.monotonic() + DRAW_SECONDS
        while self._call("Runtime.evaluate", expression=is_drawn)["result"].get("value") is not True:
            if time.monotonic() > end:
                raise TimeoutError("The card was not drawn in time")
            time.sleep(0.005)
        picture = self._call("Page.captureScreenshot", format="png")["data"]
        return Image.open(io.BytesIO(base64.b64decode(picture))).convert("RGBA")

    def _call(self, method: str, **parameters: Any) -> dict[str, Any]:
        return json.loads(self._run(lambda: self._view.CoreWebView2.CallDevToolsProtocolMethodAsync(method, json.dumps(parameters))))

    def _run(self, start: Callable[[], Any]) -> Any:
        """WebView2 works only on the thread of the window, so start there and wait here."""
        from System import Action

        found: dict[str, Any] = {}
        is_ready = threading.Event()

        def keep(read: Callable[[], Any]) -> None:
            try:
                found["result"] = read()
            except Exception as error:
                found["error"] = error
            is_ready.set()

        def begin() -> None:
            try:
                task = start()
                task.GetAwaiter().OnCompleted(Action(lambda: keep(lambda: task.Result)))
            except Exception as error:
                found["error"] = error
                is_ready.set()

        self._window.native.BeginInvoke(Action(begin))
        if not is_ready.wait(STEP_SECONDS):
            raise TimeoutError("WebView2 did not answer")
        if "error" in found:
            raise found["error"]
        return found["result"]
