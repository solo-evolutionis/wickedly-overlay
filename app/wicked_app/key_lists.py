from __future__ import annotations

import json
import threading
import time
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable

from .highlights import is_for_build
from .places import LISTS, PlaceOwners, place_on_screen


LOOK_SECONDS = 0.05
LOOK_SECONDS_OUTSIDE_GAME = 0.5
SHOWN_OF_A_SOURCE = ("name", "image", "rarity", "quantity", "place", "merchant", "shopLevel", "stockLevel", "activity")


def shop_list_content(cards: Iterable[dict[str, Any]], answers: dict[str, dict[str, Any]], has_build: bool) -> str:
    """Everything that can change the list. Without a change the old picture is still right."""
    offers = [card for card in cards if card["place"] in ("shop", "trade") or (card["place"] in ("sold", "reward") and is_for_build(answers[card["key"]]))]
    trades = [card for card in offers if card["place"] == "trade" and (card["affordable"] or answers[card["key"]]["reasons"])]
    needed = Counter()
    for cost in (cost for card in trades for cost in card["price"]):
        needed[cost["name"]] += cost["count"]
    held = {cost["name"]: min(cost["held"], needed[cost["name"]]) for card in trades for cost in card["price"]}
    offered = [[card["key"], card.get("quantity"), card.get("affordable"), answers[card["key"]]] for card in sorted(offers, key=lambda card: card["key"])]
    merchants = sorted({card.get("merchant") or "" for card in cards if card["place"] in ("shop", "trade", "later")})
    return json.dumps([has_build, offered, held, merchants], sort_keys=True)


def build_list_content(
    build: dict[str, Any] | None,
    advice: dict[str, Any] | None,
    cards: Iterable[dict[str, Any]],
    classes: Iterable[dict[str, Any]],
    answers: dict[str, dict[str, Any]],
) -> str:
    """The same for the list of the active build."""
    if build is None:
        return json.dumps(None)
    sources = {card["id"]: card for card in cards}
    unlocked = {trait["id"] for source in classes for trait in source["traits"] if trait["unlocked"]}

    def shown(need: dict[str, Any]) -> list[Any]:
        name = [need.get("label") or need.get("name"), need.get("image")]
        if need["status"] == "missing":  # the list says where the other parts come from, but gives no reason for an enchantment
            return [name, "" if "label" in need else need["note"]]
        source = sources.get(need.get("cardId"))
        return [name, need["status"], need["note"], need.get("isNow"), source and [source[field] for field in SHOWN_OF_A_SOURCE], source and answers[source["key"]]]

    def worn(piece: dict[str, Any]) -> list[Any]:
        card = sources.get(piece["base"]["cardId"])
        return [piece["image"], piece["rarity"], *(card and [*(card[field] for field in SHOWN_OF_A_SOURCE), answers[card["key"]]] or [])]

    pieces = [
        [piece["name"], piece["done"], piece["total"], piece["gemSlots"], piece["makeRoom"], worn(piece)]
        + [[shown(need) for need in needs if need["status"] != "done"] for needs in ([piece["base"]], piece["effects"], piece["gems"], piece["runes"])]
        for piece in advice["pieces"]
    ]
    traits = [trait["id"] in unlocked for trait in build["traits"]]
    wear = [[[sources[item["cardId"]][field] for field in SHOWN_OF_A_SOURCE], item["note"]] for item in advice["wearNow"]]
    return json.dumps([build["name"], advice["steps"], wear, pieces, sum(traits), len(traits), advice["traitWeapons"][:1]], sort_keys=True)


class KeyList:
    """A page of the app on top of the game, behind a key. One thread draws the list, one shows it when the player asks."""

    def __init__(
        self,
        *,
        name: str,
        query: str,
        make_key: Callable[[Any], Any],
        taken_message: str,
        owners: PlaceOwners,
        read_content: Callable[[], Any],
        is_on: bool,
        address: str,
        work_dir: Path,
    ) -> None:
        self._name = name
        self._query = query
        self._make_key = make_key
        self._taken_message = taken_message
        self._owners = owners
        self._read_content = read_content
        self._address = address
        self._work_dir = work_dir
        self._wake = threading.Event()
        self._is_stopped = False
        self._drawn_content: tuple[float, Any] | None = None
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
        return self._owners.is_open(self)

    def open(self) -> None:
        self._owners.open(self, LISTS)
        if self._picture is None:
            self._wake.set()

    def close(self) -> None:
        self._owners.close(self)

    def _draw_loop(self) -> None:
        from . import overlay  # needs Windows

        overlay.use_real_pixels()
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
        self._picture = overlay.draw_card(f"{self._address}/overlay?{self._query}&height={LISTS.height}", self._work_dir, scale)
        self._drawn_content = content
        self._picture_error = ""

    def follow_key(self, is_pressed: bool, is_in_game: bool) -> None:
        if is_pressed and is_in_game and not self.is_asked:
            self.open()
        elif is_pressed or not is_in_game:
            self.close()
        else:
            self._owners.close_old_list(self)

    def _show_loop(self) -> None:
        from . import overlay

        overlay.use_real_pixels()
        key = self._make_key(overlay)
        window = loaded = loaded_at = None
        is_shown = False
        while not self._is_stopped:
            is_in_game = self.is_on and overlay.is_game_in_front()
            key.listen(is_in_game)
            self._key_error = self._taken_message if key.is_taken else ""
            self.follow_key(key.was_pressed(), is_in_game)
            try:
                picture, place = self._picture, self._owners.place_now(LISTS)
                if is_in_game and picture and place:  # loaded before the player asks, so the key only has to show it
                    corner = place_on_screen(place, overlay.window_rect(overlay.find_game()), picture.size)
                    if picture is not loaded or corner != loaded_at:
                        window = window or overlay.OverlayWindow()
                        window.prepare(picture, *corner)
                        loaded, loaded_at = picture, corner
                is_asked = self.is_asked
                if window and is_shown != is_asked:
                    window.show_again() if is_asked else window.hide()
                    is_shown = is_asked
            except OSError as error:
                self._picture_error = f"The {self._name} could not be shown. ({error})"
                self.close()
            overlay.wait_for_key(LOOK_SECONDS if is_in_game else LOOK_SECONDS_OUTSIDE_GAME)
        if window:
            window.close()
        key.listen(False)


class ListSteps:
    """Both sticks step through the lists that are on, and then close them."""

    def __init__(self, lists: Iterable[KeyList]) -> None:
        self._lists = list(lists)
        self._is_stopped = False

    def start(self) -> None:
        threading.Thread(target=self._loop, name="list-steps", daemon=True).start()

    def stop(self) -> None:
        self._is_stopped = True

    def step(self) -> None:
        lists = [key_list for key_list in self._lists if key_list.is_on]
        is_asked = [key_list.is_asked for key_list in lists]
        following = is_asked.index(True) + 1 if True in is_asked else 0
        if following < len(lists):
            lists[following].open()
        elif lists:
            lists[-1].close()

    def _loop(self) -> None:
        from . import overlay  # needs Windows

        sticks = overlay.BothSticks()
        while not self._is_stopped:
            is_listening = any(key_list.is_on for key_list in self._lists) and overlay.is_game_in_front()
            if is_listening and sticks.was_pressed():
                self.step()
            time.sleep(LOOK_SECONDS if is_listening else LOOK_SECONDS_OUTSIDE_GAME)
