from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlencode

from .highlights import highlight_reasons


OWN_PLACES = {"equipped", "bag", "stash", "quest"}
MOST_CARDS = 3
MOST_ROWS = 6
WAIT_FOR_GAME_SECONDS = 60
SHOW_SECONDS = 8
SHOW_SECONDS_PER_EXTRA_CARD = 3
SHOW_SECONDS_PER_ROW = 1


class Pickups:
    """Finds the items that are new since the last look. The first look finds nothing."""

    def __init__(self) -> None:
        self._seen: dict[str, float] | None = None

    def find(
        self, cards: Iterable[dict[str, Any]], advice: dict[str, Any] | None, enabled: set[str]
    ) -> tuple[list[str], list[str]]:
        """The useful items, which have a reason that is on, and the other items. A stack that grew is new too, but gets no second card."""
        cards = list(cards)
        worn = [card for card in cards if card["place"] == "equipped"]
        owned = {card["key"]: card for card in cards if card["newAt"] is not None and card["place"] in OWN_PLACES}
        times = {key: card["newAt"] for key, card in owned.items()}
        if self._seen is None:
            self._seen = times
        new = [card for key, card in owned.items() if self._seen.get(key) != times[key]]
        useful = [card["key"] for card in new if card["key"] not in self._seen and highlight_reasons(card, worn, advice, enabled)]
        others = sorted((card for card in new if card["key"] not in useful), key=lambda card: card["slot"] is None)
        self._seen = {**self._seen, **times}
        return useful, [card["key"] for card in others]


class PickupOverlay:
    """Shows useful pickups on top of the game. Drawing takes seconds, so it has its own thread."""

    def __init__(self, *, find_pickups: Callable[[], tuple[list[str], list[str]]], address: str, work_dir: Path) -> None:
        self._find_pickups = find_pickups
        self._address = address
        self._work_dir = work_dir
        self._wake = threading.Event()
        self._is_stopped = False
        self._has_new_save = False
        self._wants_example = False
        self.error = ""

    def start(self) -> None:
        threading.Thread(target=self._loop, name="pickup-overlay", daemon=True).start()

    def stop(self) -> None:
        self._is_stopped = True
        self._wake.set()

    def save_was_read(self) -> None:
        self._has_new_save = True
        self._wake.set()

    def show_example(self) -> None:
        self._wants_example = True
        self._wake.set()

    def _loop(self) -> None:
        while not self._is_stopped:
            self._wake.wait()
            self._wake.clear()
            try:
                if self._has_new_save:
                    self._has_new_save = False
                    useful, others = self._find_pickups()
                    if useful:
                        self._show(useful, others)
                if self._wants_example:
                    self._wants_example = False
                    self._show([], [])
            except Exception as error:  # a card that fails must not stop the next one
                traceback.print_exc()
                self.error = f"The last card could not be shown. ({error})"

    def _show(self, useful: list[str], others: list[str]) -> None:
        from . import overlay  # needs Windows

        end = time.monotonic() + WAIT_FOR_GAME_SECONDS
        while not overlay.is_game_in_front():
            if self._is_stopped or time.monotonic() > end:
                return
            time.sleep(0.5)
        cards = useful[:MOST_CARDS]
        rest = [*useful[MOST_CARDS:], *others]
        rows = rest[:MOST_ROWS]
        query = urlencode([("card", key) for key in cards] + [("row", key) for key in rows] + [("more", len(rest) - len(rows))])
        seconds = SHOW_SECONDS + SHOW_SECONDS_PER_EXTRA_CARD * max(0, len(cards) - 1) + SHOW_SECONDS_PER_ROW * len(rows)
        overlay.show_over_game(f"{self._address}/overlay?{query}", self._work_dir, seconds)
        self.error = ""
