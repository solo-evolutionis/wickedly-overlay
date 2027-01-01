from __future__ import annotations

import json
import threading
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable


LOOK_SECONDS = 0.05
LOOK_SECONDS_OUTSIDE_GAME = 0.5


def shop_list_content(cards: Iterable[dict[str, Any]], advice: dict[str, Any] | None, reasons: dict[str, list[dict[str, Any]]]) -> str:
    """Everything that can change the list. Without a change the old picture is still right."""
    wanted = advice["cards"] if advice else {}
    offers = [card for card in cards if card["place"] in ("shop", "trade") or (card["place"] in ("sold", "reward") and card["id"] in wanted)]
    trades = [card for card in offers if card["place"] == "trade" and (card["affordable"] or card["id"] in wanted or reasons.get(card["key"]))]
    needed = Counter()
    for cost in (cost for card in trades for cost in card["price"]):
        needed[cost["name"]] += cost["count"]
    held = {cost["name"]: min(cost["held"], needed[cost["name"]]) for card in trades for cost in card["price"]}
    offered = sorted(
        (card["key"], card.get("affordable", False), wanted.get(card["id"], {}).get("detail", ""), [reason["word"] for reason in reasons.get(card["key"], [])])
        for card in offers
    )
    return json.dumps([advice is not None, offered, held], sort_keys=True)


class ShopList:
    """What to buy and trade, on top of the game. One thread draws the list, one shows it when the player asks."""

    def __init__(self, *, read_content: Callable[[], str], is_on: bool, address: str, work_dir: Path) -> None:
        self._read_content = read_content
        self._address = address
        self._work_dir = work_dir
        self._wake = threading.Event()
        self._is_stopped = False
        self._is_asked = False
        self._drawn_content: str | None = None
        self._picture: Any = None
        self.is_on = is_on
        self.error = ""

    def start(self) -> None:
        for work in (self._draw_loop, self._show_loop):
            threading.Thread(target=work, name="shop-list", daemon=True).start()

    def stop(self) -> None:
        self._is_stopped = True
        self._wake.set()

    def save_was_read(self) -> None:
        self._wake.set()

    def _draw_loop(self) -> None:
        while not self._is_stopped:
            self._wake.wait()
            self._wake.clear()
            try:
                self.draw_if_changed()
            except Exception as error:  # the next save must get a new chance
                traceback.print_exc()
                self.error = f"The shop list could not be drawn. ({error})"

    def draw_if_changed(self) -> None:
        from . import overlay  # needs Windows

        if not self.is_on or (game := overlay.find_game()) is None:
            return
        content = self._read_content()
        if content == self._drawn_content:
            return
        scale = overlay.card_scale(overlay.window_rect(game))
        self._picture = overlay.draw_card(f"{self._address}/overlay?list=1", self._work_dir, scale)
        self._drawn_content = content
        self.error = ""

    def _show_loop(self) -> None:
        from . import overlay

        overlay.use_real_pixels()
        keys = overlay.ListKeys()
        window = loaded = None
        is_shown = False
        while not self._is_stopped:
            is_in_game = self.is_on and overlay.is_game_in_front()
            if not keys.listen(is_in_game):
                self.error = "Another program uses F7. The controller buttons still work."
            if keys.were_pressed() and is_in_game:
                self._is_asked = not self._is_asked
                if self._picture is None:
                    self._wake.set()
            if not is_in_game:
                self._is_asked = False
            try:
                if is_in_game and self._picture is not loaded:  # loaded before the player asks, so the key only has to show it
                    window = window or overlay.OverlayWindow()
                    picture = self._picture
                    window.prepare(picture, *overlay.list_place(overlay.window_rect(overlay.find_game()), picture))
                    loaded = picture
                if window and is_shown != self._is_asked:
                    window.show_again() if self._is_asked else window.hide()
                    is_shown = self._is_asked
            except OSError as error:
                self.error = f"The shop list could not be shown. ({error})"
                self._is_asked = False
            overlay.wait_for_key(LOOK_SECONDS if is_in_game else LOOK_SECONDS_OUTSIDE_GAME)
        if window:
            window.close()
        keys.listen(False)
