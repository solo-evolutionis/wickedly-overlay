#!/usr/bin/env python3
"""Show the item card over the game, and measure whether the game keeps its focus and frame rate."""
from __future__ import annotations

import argparse
import ctypes
import json
import subprocess
import sys
import threading
import time
import urllib.request
import winsound
from ctypes import wintypes
from pathlib import Path
from urllib.parse import urljoin

import webview

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.wicked_app import overlay
from app.wicked_app.card_drawer import CardDrawer
from app.wicked_app.overlay import OverlayWindow, draw_card, find_game, handle_messages, user32, window_rect
from app.wicked_app.overlay_check import compare, is_fast_enough, read_frames
from app.wicked_app.places import CARD, card_scale, place_on_screen

BLOCK_SECONDS = 10
BLOCKS = (False, True, True, False, False, True, True, False)
LONGEST_RECORDING = 600
WORK_DIR = REPO_ROOT / "data" / "scratch" / "overlay"

user32.WindowFromPoint.restype, user32.WindowFromPoint.argtypes = wintypes.HWND, [wintypes.POINT]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]


class FrameRecorder:
    """The frame recorder of Windows. It runs as administrator, so files tell it when to stop."""

    def __init__(self, folder: Path) -> None:
        self.recording, self.table = folder / "frames.etl", folder / "frames.csv"
        self.state, self.stop_request = folder / "recorder.txt", folder / "stop"
        folder.mkdir(parents=True, exist_ok=True)
        for path in (self.recording, self.table, self.state, self.stop_request):
            path.unlink(missing_ok=True)

    def command(self) -> str:
        state, stop_request = (str(path).replace("'", "''") for path in (self.state, self.stop_request))
        recording = str(self.recording).replace("'", "''")
        return (
            f"$answer = logman start WickedOverlayTest -p Microsoft-Windows-DXGI 0x2 -o '{recording}' -ets | Out-String; "
            f"if ($LASTEXITCODE -ne 0) {{ Set-Content '{state}' $answer; exit 1 }}; "
            f"Set-Content '{state}' 'started'; $end = (Get-Date).AddSeconds({LONGEST_RECORDING}); "
            f"while (-not (Test-Path '{stop_request}') -and (Get-Date) -lt $end) {{ Start-Sleep -Milliseconds 500 }}; "
            f"logman stop WickedOverlayTest -ets | Out-Null; Set-Content '{state}' 'stopped'"
        )

    def start(self) -> None:
        options = subprocess.list2cmdline(["-NoProfile", "-Command", self.command()])
        if ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", options, None, 0) <= 32:
            raise SystemExit("The frame recorder was not started, because Windows did not get your permission.")
        self._wait_for("started")
        if self.recording.is_file():
            return
        self.stop()
        raise SystemExit(f"The frame recorder started, but it did not make {self.recording}.")

    def stop(self) -> None:
        self.stop_request.touch()

    def frames(self, process_id: int) -> list[float]:
        self._wait_for("stopped")
        subprocess.run(["tracerpt", self.recording, "-o", self.table, "-of", "CSV", "-y"], check=True, capture_output=True)
        return read_frames(self.table, process_id)

    def _wait_for(self, wanted: str) -> None:
        end, found = time.monotonic() + 30, ""
        while time.monotonic() < end:
            found = self.state.read_text(errors="replace").strip() if self.state.is_file() else ""
            if found == wanted:
                return
            if found not in ("", "started", "stopped"):
                break
            time.sleep(0.2)
        raise SystemExit(f"The frame recorder did not get to '{wanted}'. It said: {found or 'nothing'}")


def wait_for_game(game: int, seconds: float) -> None:
    since = time.monotonic()
    while time.monotonic() - since < seconds:
        if user32.GetForegroundWindow() != game:
            since = time.monotonic()
        time.sleep(0.1)


def draw_again_and_again(address: str, scale: float, is_wanted: threading.Event) -> None:
    while is_wanted.wait():
        draw_card(address, WORK_DIR, scale)
        time.sleep(0.5)  # far more often than the app needs, and about as often as Edge could


def switch_shop_highlights(address: str, is_on: bool) -> None:
    body = json.dumps({"option": "shop-highlights", "on": is_on}).encode()
    request = urllib.request.Request(urljoin(address, "/api/overlay"), body, {"Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=10).close()


def are_shop_highlights_on(address: str) -> bool:
    with urllib.request.urlopen(urljoin(address, "/api/status"), timeout=10) as response:
        return json.load(response)["overlay"]["shopHighlights"]["on"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--address", default=f"http://127.0.0.1:8765/overlay?look=found&height={CARD.height}")
    parser.add_argument("--seconds", type=float, default=8, help="how long the card stays without --measure")
    parser.add_argument("--measure", action="store_true", help="measure the frame rate with and without the card")
    parser.add_argument("--draw", action="store_true", help="also draw the card again and again while it is shown, with --measure")
    parser.add_argument("--shop", action="store_true", help="switch the marks in the shop and the bag on and off instead of showing a card, with --measure")
    arguments = parser.parse_args()
    game = find_game()
    if game is None:
        raise SystemExit("Start the game first.")

    # The app draws its cards in its own WebView2, so the test does the same.
    window = webview.create_window("Overlay test", arguments.address, x=-4000, y=0, focus=False)
    overlay.draw_in_window = CardDrawer(window).draw
    webview.start(run_and_close, (arguments, game, window), gui="edgechromium")


def run_and_close(arguments: argparse.Namespace, game: int, window: webview.Window) -> None:
    try:
        run(arguments, game)
    except SystemExit as reason:
        print(reason)
    finally:
        window.destroy()


def run(arguments: argparse.Namespace, game: int) -> None:
    game_process = wintypes.DWORD()
    user32.GetWindowThreadProcessId(game, ctypes.byref(game_process))
    try:
        urllib.request.urlopen(arguments.address, timeout=10).close()
    except OSError as error:
        raise SystemExit(f"Start the app again first. It does not show the overlay card yet ({error}).") from error
    window = OverlayWindow()
    area = window_rect(game)
    card = draw_card(arguments.address, WORK_DIR, card_scale(area))
    place = place_on_screen(CARD, area, card.size)
    is_drawing = threading.Event()
    if arguments.draw:
        threading.Thread(target=draw_again_and_again, args=(arguments.address, card_scale(area), is_drawing), daemon=True).start()
    middle = wintypes.POINT(place[0] + card.width // 2, place[1] + card.height // 2)

    had_highlights = arguments.shop and are_shop_highlights_on(arguments.address)
    recorder = FrameRecorder(WORK_DIR)
    blocks, blocks_without_focus, clicks_blocked = [], 0, 0
    if arguments.measure:
        recorder.start()
        print("The frame recorder works.")
    try:
        print("Go to the game and stand still. The test starts when the game is in front for 5 seconds.")
        wait_for_game(game, 5)
        for shown in BLOCKS if arguments.measure else (True,):
            if arguments.shop:
                switch_shop_highlights(arguments.address, shown)
            else:
                window.show(card, *place) if shown else window.hide()
            is_drawing.set() if shown else is_drawing.clear()
            start, has_focus = time.time(), True
            end = time.monotonic() + (BLOCK_SECONDS if arguments.measure else arguments.seconds)
            while time.monotonic() < end:
                handle_messages()
                has_focus = has_focus and user32.GetForegroundWindow() == game
                clicks_blocked += user32.WindowFromPoint(middle) == window.handle
                time.sleep(0.05)
            if has_focus:
                blocks.append((shown, start, time.time()))
            else:
                blocks_without_focus += 1
    finally:
        is_drawing.clear()
        window.close()
        recorder.stop()
        if arguments.shop:
            switch_shop_highlights(arguments.address, had_highlights)
    winsound.MessageBeep()
    print("Game kept the focus: " + ("yes" if blocks_without_focus == 0 else f"no, not in {blocks_without_focus} parts. They do not count."))
    print(f"Clicks go to the game: {'yes' if clicks_blocked == 0 else 'no'}")

    if arguments.measure:
        try:
            result = compare(recorder.frames(game_process.value), blocks)
        except ValueError as error:
            raise SystemExit(f"No result: {error}.") from error
        for name, found in result.items():
            print(f"{name:>8} {'the marks' if arguments.shop else 'the card'}: {found['fps']} fps, slowest 1%: {found['slowest1PercentFps']} fps")
            print(f"         per part {found['blocks']}, slowest 1% {found['slowestBlocks']}")
        print("Result: the overlay is fast enough." if is_fast_enough(result) else "Result: the overlay makes the game slower.")


if __name__ == "__main__":
    main()
