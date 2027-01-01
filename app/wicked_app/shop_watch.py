from __future__ import annotations

import json
import threading
import traceback
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlencode

from PIL import Image, ImageChops

from .highlights import mark_over_game
from .item_card import ScreenReader
from .marks import slot_mark
from .places import CARD, PlaceOwners, place_on_screen
from .shop_on_screen import (
    BAG,
    BAG_TAB,
    BUTTONS,
    SLOT,
    STOCK,
    Area,
    ItemGrid,
    ScreenLayout,
    SeenGrid,
    part_of_screen,
    read_layout,
    sure_marks,
    text_picture,
)


LOOK_SECONDS = 1.0
LOOK_SECONDS_IN_SHOP = 0.25
LOOKS_PER_GRID = 4  # the items change less often than the shop closes
SECONDS_AFTER_ERROR = 10.0
SAME_PLACE = 12  # the world moves a little behind the items
TEXT_PARTS = (63, 9)  # about one letter each


class ShopWatch:
    """Sees when you trade with a merchant, and marks the items there and in your bag. It only reads pictures of the game window."""

    def __init__(
        self,
        *,
        read_cards: Callable[[], tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]],
        read_keys: Callable[[], list[bool]],
        reader: ScreenReader,
        owners: PlaceOwners,
        assets: Path,
        is_on: bool,
        address: str,
        work_dir: Path,
    ) -> None:
        self._read_cards = read_cards
        self._read_keys = read_keys
        self._reader = reader
        self._owners = owners
        self._assets = assets
        self._address = address
        self._work_dir = work_dir
        self._wake = threading.Event()
        self._is_stopped = False
        self._looks = 0
        self._merchant: str | None = None
        self._bag_tab: str | None = None
        self._cards: tuple[list[dict[str, Any]], dict[str, dict[str, Any]]] = ([], {})
        self._content = ""  # the cards as text, to see a change
        self._are_cards_old = True
        self._text: tuple[Image.Image, tuple[ScreenLayout | None, str | None]] | None = None
        self._seen: tuple[str, Image.Image] | None = None
        self._pictures: dict[str, Image.Image] = {}
        self._list_window: Any = None
        self._marks_window: Any = None
        self._shown_marks: Any = None
        self._is_list_shown = False
        self.is_on = is_on
        self.error = ""

    def start(self) -> None:
        threading.Thread(target=self._loop, name="shop-watch", daemon=True).start()

    def stop(self) -> None:
        self._is_stopped = True
        self._wake.set()

    def save_was_read(self) -> None:
        self._are_cards_old = True
        self._looks = 0
        self._wake.set()

    def owners_changed(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        from . import overlay  # needs Windows

        overlay.use_real_pixels()
        while not self._is_stopped:
            seconds = LOOK_SECONDS
            try:
                is_needed = self.is_on or self._owners.is_list_open()  # a list has another place in a shop
                if is_needed and overlay.is_game_in_front() and self.look(overlay):
                    seconds = LOOK_SECONDS_IN_SHOP
                else:
                    self.hide()
                    self._owners.set_shop(False)
            except Exception as error:  # the next look must get a new chance
                traceback.print_exc()
                self.error = f"The shop could not be read. ({error})"
                self.hide()
                seconds = SECONDS_AFTER_ERROR
            overlay.handle_messages()
            self._wake.wait(seconds)
            self._wake.clear()
        self.hide()

    def look(self, overlay: Any) -> bool:
        """True while a shop is on the screen. Then the marks are there too, and its list when no key took the place."""
        self._give_way()
        game = overlay.window_rect(overlay.find_game())
        if part_of_screen(game, BUTTONS) is None:
            return False
        layout, bag_tab = self._read_layout(overlay, game)
        if layout is None:
            return False
        self._owners.set_shop(True)
        if not self.is_on or not layout.grids:
            self.hide()
            return True
        if bag_tab != self._bag_tab:  # the marks are on the items of the other tab
            self._hide_marks()
            self._bag_tab, self._looks = bag_tab, 0
        if self._looks % LOOKS_PER_GRID == 0:
            self._look_at_items(overlay, game, layout)
            self.error = ""
        self._looks += 1
        self._show_list_when_free()
        return True

    def hide(self) -> None:
        self._looks, self._seen, self._merchant, self._bag_tab = 0, None, None, None
        self._are_cards_old = True
        self._hide_windows()

    def _read_layout(self, overlay: Any, game: Area) -> tuple[ScreenLayout | None, str | None]:
        """Reading text costs most, so the same picture is read once. What was not clear is read again."""
        picture = text_picture(*(overlay.copy_screen(part_of_screen(game, part)) for part in (BAG_TAB, BUTTONS)))
        if self._text and _is_same(self._text[0], picture, (0, 0, *picture.size), TEXT_PARTS):
            return self._text[1]
        found = read_layout(self._reader.read(picture))
        self._text = (picture, found) if all(found) else None
        return found

    def _look_at_items(self, overlay: Any, game: Area, layout: ScreenLayout) -> None:
        area = layout.area()
        screen_area = part_of_screen(game, area)
        picture = overlay.take_picture(screen_area)
        if self._are_cards_old:
            self._are_cards_old = False
            self._cards = self._read_cards()
            self._content = json.dumps([self._cards, self._read_keys()], sort_keys=True)
        cards, answers = self._cards
        content = f"{game} {self._bag_tab} {self._content}"
        if self._seen and self._seen[0] == content and _are_same_items(self._seen[1], picture, area, layout.grids):
            return
        grids = {grid.cards: SeenGrid(picture, area, grid, self._assets) for grid in layout.grids}
        sellable = [card for card in cards if card["place"] != "bag"]
        known = [card for card in sellable if card["merchant"] == self._merchant]
        merchant = self._merchant = grids[STOCK].merchant(known) or grids[STOCK].merchant(sellable)
        sold = [card for card in sellable if card["merchant"] == merchant]
        bag = [card for card in cards if card["place"] == "bag"] if self._bag_tab else []
        items = {STOCK: grids[STOCK].items(sold), BAG: grids[BAG].items(bag)}
        self._seen = (content, picture)

        wanted = {card["key"]: mark_over_game(card, answers[card["key"]]) for card in cards}
        marks = [(grid, sure_marks(items[grid.cards], wanted)) for grid in layout.grids]
        self._show_marks(overlay, picture.size, area, marks, screen_area[:2])
        if merchant is None:
            self._hide_list()
            return
        on_screen = {card["key"] for same in items[STOCK].values() for card in same}  # the save still has what you just bought
        self._prepare_list(overlay, game, merchant, [card for card in sold if card["key"] in on_screen and answers[card["key"]]["reasons"]], answers)

    def _show_marks(self, overlay: Any, size: tuple[int, int], area: Area, marks: list[tuple[ItemGrid, dict[int, str]]], corner: tuple[int, int]) -> None:
        if not any(found for _grid, found in marks):
            self._hide_marks()
        elif (size, marks, corner) != self._shown_marks:
            self._marks_window = self._marks_window or overlay.OverlayWindow()
            self._marks_window.show(draw_marks(size, area, marks), *corner)
            self._shown_marks = (size, marks, corner)

    def _hide_marks(self) -> None:
        if self._marks_window:
            self._marks_window.hide()
        self._shown_marks = None

    def _prepare_list(
        self, overlay: Any, game: tuple[int, int, int, int], merchant: str, offers: list[dict[str, Any]], answers: dict[str, dict[str, Any]]
    ) -> None:
        scale = overlay.card_scale(game)
        content = json.dumps([scale, merchant, self._read_keys(), [(card, answers[card["key"]]) for card in offers]], sort_keys=True)
        picture = self._pictures.get(content)
        if picture is None:
            query = urlencode([("list", 1), ("shop", merchant), *(("item", card["key"]) for card in offers), ("height", CARD.height)])
            picture = overlay.draw_card(f"{self._address}/overlay?{query}", self._work_dir, scale)
            self._pictures = {content: picture}
        self._list_window = self._list_window or overlay.OverlayWindow()
        self._list_window.prepare(picture, *place_on_screen(CARD, game, picture.size))

    def _give_way(self) -> None:
        if self._is_list_shown and self._owners.is_taken(CARD):
            self._list_window.hide()
            self._is_list_shown = False

    def _show_list_when_free(self) -> None:
        self._give_way()
        if self._list_window and not self._is_list_shown and not self._owners.is_taken(CARD):
            self._list_window.show_again()
            self._is_list_shown = True

    def _hide_list(self) -> None:
        if self._list_window:
            self._list_window.close()
        self._list_window, self._is_list_shown = None, False

    def _hide_windows(self) -> None:
        self._hide_list()
        if self._marks_window:
            self._marks_window.close()
        self._marks_window = self._shown_marks = None


def draw_marks(size: tuple[int, int], area: Area, marks: list[tuple[ItemGrid, dict[int, str]]]) -> Image.Image:
    """The marks on the slots of these places, as large as the area."""
    scale = size[0] / (area[2] - area[0])
    width, height = (round(side * scale) for side in SLOT)
    drawn = Image.new("RGBA", size)
    for grid, found in marks:
        for place, mark in found.items():
            left, top = grid.slot(place)
            drawn.paste(slot_mark(mark, width, height), (round((left - area[0]) * scale), round((top - area[1]) * scale)))
    return drawn


def _are_same_items(old: Image.Image, new: Image.Image, area: Area, grids: tuple[ItemGrid, ...]) -> bool:
    scale = new.width / (area[2] - area[0])
    boxes = []
    for grid in grids:
        (left, top), (right, bottom) = grid.slot(0), grid.slot(grid.columns * grid.rows - 1)
        boxes.append((left - area[0], top - area[1], right + SLOT[0] - area[0], bottom + SLOT[1] - area[1]))
    return all(_is_same(old, new, [edge * scale for edge in box], (grid.columns, grid.rows)) for grid, box in zip(grids, boxes))


def _is_same(old: Image.Image, new: Image.Image, box: Iterable[float], parts: tuple[int, int]) -> bool:
    """If no part of the box changed much."""
    if old.size != new.size:
        return False
    change = ImageChops.difference(old, new).convert("L").resize(parts, Image.Resampling.BOX, box=tuple(box))
    return change.getextrema()[1] < SAME_PLACE
