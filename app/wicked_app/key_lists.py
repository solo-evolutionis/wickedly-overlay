from __future__ import annotations

import json
import threading
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable


LOOK_SECONDS = 0.05
LOOK_SECONDS_OUTSIDE_GAME = 0.5
SHOWN_OF_A_SOURCE = ("name", "image", "rarity", "quantity", "place", "merchant", "shopLevel", "stockLevel", "activity")


def shop_list_content(cards: Iterable[dict[str, Any]], advice: dict[str, Any] | None, reasons: dict[str, list[dict[str, Any]]]) -> str:
    """Everything that can change the list. Without a change the old picture is still right."""
    wanted = advice["cards"] if advice else {}
    offers = [card for card in cards if card["place"] in ("shop", "trade") or (card["place"] in ("sold", "reward") and card["id"] in wanted)]
    trades = [card for card in offers if card["place"] == "trade" and (card["affordable"] or card["id"] in wanted or reasons.get(card["key"]))]
    needed = Counter()
    for cost in (cost for card in trades for cost in card["price"]):
        needed[cost["name"]] += cost["count"]
    held = {cost["name"]: min(cost["held"], needed[cost["name"]]) for card in trades for cost in card["price"]}
    offered = [
        [card["key"], card.get("quantity"), card.get("affordable"), advice is None and card.get("owned"), wanted.get(card["id"]), reasons.get(card["key"], [])]
        for card in sorted(offers, key=lambda card: card["key"])
    ]
    merchants = sorted({card.get("merchant") or "" for card in cards if card["place"] in ("shop", "trade", "later")})
    return json.dumps([advice is not None, offered, held, merchants], sort_keys=True)


def build_list_content(
    build: dict[str, Any] | None, advice: dict[str, Any] | None, cards: Iterable[dict[str, Any]], classes: Iterable[dict[str, Any]]
) -> str:
    """The same for the list of the active build."""
    if build is None:
        return json.dumps(None)
    sources = {card["id"]: card for card in cards}
    unlocked = {trait["id"] for source in classes for trait in source["traits"] if trait["unlocked"]}

    def shown(need: dict[str, Any]) -> list[Any]:
        name = need.get("label") or need.get("name")
        if need["status"] == "missing":  # the list leaves out the reason
            return [name]
        source = sources.get(need.get("cardId"))
        donor = [need.get("isNow"), need.get("wait")]
        return [name, need["status"], need["note"], donor, source and [source[field] for field in SHOWN_OF_A_SOURCE], source and advice["cards"][source["id"]]]

    pieces = [
        [piece["name"], piece["done"], piece["total"]]
        + [[shown(need) for need in needs if need["status"] != "done"] for needs in ([piece["base"]], piece["effects"], piece["gems"], piece["runes"])]
        for piece in advice["pieces"]
    ]
    traits = [trait["id"] in unlocked for trait in build["traits"]]
    return json.dumps([build["name"], pieces, sum(traits), len(traits)], sort_keys=True)


class OpenList:
    """The list that the player has open. All lists use the same place on the screen, so there is one at most."""

    def __init__(self) -> None:
        self._open: KeyList | None = None

    def is_open(self, key_list: KeyList) -> bool:
        return self._open is key_list

    def toggle(self, key_list: KeyList) -> None:
        self._open = None if self.is_open(key_list) else key_list

    def close(self, key_list: KeyList) -> None:
        if self.is_open(key_list):
            self._open = None


class KeyList:
    """A page of the app on top of the game, behind a key. One thread draws the list, one shows it when the player asks."""

    def __init__(
        self,
        *,
        name: str,
        query: str,
        make_key: Callable[[Any], Any],
        taken_message: str,
        open_list: OpenList,
        read_content: Callable[[], str],
        is_on: bool,
        address: str,
        work_dir: Path,
    ) -> None:
        self._name = name
        self._query = query
        self._make_key = make_key
        self._taken_message = taken_message
        self._open_list = open_list
        self._read_content = read_content
        self._address = address
        self._work_dir = work_dir
        self._wake = threading.Event()
        self._is_stopped = False
        self._drawn_content: tuple[float, str] | None = None
        self._picture: Any = None
        self._key_error = ""
        self._picture_error = ""
        self.is_on = is_on

    def start(self) -> None:
        for work in (self._draw_loop, self._show_loop):
            threading.Thread(target=work, name=self._name, daemon=True).start()

    def stop(self) -> None:
        self._is_stopped = True
        self._wake.set()

    def save_was_read(self) -> None:
        self._wake.set()

    @property
    def error(self) -> str:
        return " ".join(filter(None, (self._key_error, self._picture_error)))

    @property
    def is_asked(self) -> bool:
        return self._open_list.is_open(self)

    def _draw_loop(self) -> None:
        while not self._is_stopped:
            self._wake.wait()
            self._wake.clear()
            try:
                self.draw_if_changed()
            except Exception as error:  # the next save must get a new chance
                traceback.print_exc()
                self._picture_error = f"The {self._name} could not be drawn. ({error})"

    def draw_if_changed(self) -> None:
        from . import overlay  # needs Windows

        if not self.is_on or (game := overlay.find_game()) is None:
            return
        scale = overlay.card_scale(overlay.window_rect(game))
        content = (scale, self._read_content())
        if content == self._drawn_content:
            return
        self._picture = overlay.draw_card(f"{self._address}/overlay?{self._query}", self._work_dir, scale)
        self._drawn_content = content
        self._picture_error = ""

    def follow_key(self, is_pressed: bool, is_in_game: bool) -> None:
        if not is_in_game:
            self._open_list.close(self)
        elif is_pressed:
            self._open_list.toggle(self)
            if self._picture is None:
                self._wake.set()

    def _show_loop(self) -> None:
        from . import overlay

        overlay.use_real_pixels()
        key = self._make_key(overlay)
        window = loaded = None
        is_shown = False
        while not self._is_stopped:
            is_in_game = self.is_on and overlay.is_game_in_front()
            key.listen(is_in_game)
            self._key_error = self._taken_message if key.is_taken else ""
            self.follow_key(key.was_pressed(), is_in_game)
            try:
                if is_in_game and self._picture is not loaded:  # loaded before the player asks, so the key only has to show it
                    window = window or overlay.OverlayWindow()
                    picture = self._picture
                    window.prepare(picture, *overlay.list_place(overlay.window_rect(overlay.find_game()), picture))
                    loaded = picture
                is_asked = self.is_asked
                if window and is_shown != is_asked:
                    window.show_again() if is_asked else window.hide()
                    is_shown = is_asked
            except OSError as error:
                self._picture_error = f"The {self._name} could not be shown. ({error})"
                self._open_list.close(self)
            overlay.wait_for_key(LOOK_SECONDS if is_in_game else LOOK_SECONDS_OUTSIDE_GAME)
        if window:
            window.close()
        key.listen(False)
