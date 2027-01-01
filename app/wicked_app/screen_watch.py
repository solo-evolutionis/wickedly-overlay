from __future__ import annotations

import json
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlencode

from PIL import Image, ImageChops

from .details_panel import LINE_STEP, PanelMark, panel_marks
from .equipment import SHOP_PLACES
from .highlights import mark_over_game
from .item_card import ScreenReader
from .item_screens import (
    BAG,
    BUTTONS,
    PANEL_SIZE,
    READ_ZOOM,
    SLOT,
    SOLD,
    STASH,
    STOCK,
    TEXTS,
    ItemGrid,
    ScreenLayout,
    SeenGrid,
    is_comparing,
    part_of_screen,
    read_layout,
    sure_marks,
    text_picture,
)
from .marks import slot_mark, text_mark
from .places import CARD, LISTS, Area, PlaceOwners, place_on_screen


LOOK_SECONDS = 1.0
LOOK_SECONDS_ON_SCREEN = 0.25
LOOK_SECONDS_AT_LINES = 0.1  # the player goes to the next item faster than the screen closes
LOOKS_PER_GRID = 4  # the items change less often than the screen closes
SECONDS_AFTER_ERROR = 10.0
SAME_PLACE = 12  # the world moves a little behind the items
TEXT_PARTS = (63, 12)  # about one letter each
PANEL_TEXT = (16, 421)  # from the left of the panel; the marks at the lines are outside it
PANEL_PARTS = (41, 68)  # about one letter each
MARK_LEFT, MARK_RIGHT = -12, 439
ON_SCREENS = {*SHOP_PLACES, BAG, SOLD, STASH, "equipped"}


class ScreenWatch:
    """Sees when the game shows your items or a shop, and marks what to do with them. It only reads pictures of the game window."""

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
        self._layout: ScreenLayout | None = None
        self._bag_tab: str | None = None
        self._cards: tuple[list[dict[str, Any]], dict[str, dict[str, Any]]] = ([], {})
        self._content = ""  # the cards as text, to see a change
        self._are_cards_old = True
        self._text: tuple[Image.Image, tuple[ScreenLayout | None, str | None, bool]] | None = None
        self._seen: tuple[str, Image.Image] | None = None
        self._first_columns: list[Image.Image] = []
        self._panel: Image.Image | None = None
        self._panel_area: Area | None = None
        self._read_panel = ""  # the cards as text, when the text in the panel was read
        self._pictures: dict[str, Image.Image] = {}
        self._list_window: Any = None
        self._marks_window: Any = None
        self._shown_marks: Any = None
        self._lines_window: Any = None
        self._is_list_shown = False
        self._is_comparing = False
        self.is_on = is_on
        self.error = ""

    def start(self) -> None:
        threading.Thread(target=self._loop, name="screen-watch", daemon=True).start()

    def stop(self) -> None:
        self._is_stopped = True
        self._wake.set()

    def save_was_read(self) -> None:
        self._are_cards_old = True
        self._looks = 0
        self._wake.set()

    def owners_changed(self) -> None:
        self._looks = 0
        self._wake.set()

    def _loop(self) -> None:
        from . import overlay  # needs Windows

        overlay.use_real_pixels()
        is_open = False
        while not self._is_stopped:
            seconds, was_open, is_open = LOOK_SECONDS, is_open, False
            try:
                is_needed = self.is_on or self._owners.is_list_open()  # a list has another place on these screens
                is_open = is_needed and overlay.is_game_in_front() and self.look(overlay)
                if is_open:
                    seconds = LOOK_SECONDS_ON_SCREEN
                else:
                    self.hide()
                    if not was_open:  # one look that reads the text wrong must not move an open list
                        self._owners.set_lists_place(LISTS)
            except Exception as error:  # the next look must get a new chance
                traceback.print_exc()
                self.error = f"The items on the screen could not be read. ({error})"
                self.hide()
                seconds = SECONDS_AFTER_ERROR
            overlay.handle_messages()
            self._wait(overlay, seconds)
            self._wake.clear()
        self.hide()

    def _wait(self, overlay: Any, seconds: float) -> None:
        """A mark at a line goes away as soon as the panel shows something else."""
        end = time.monotonic() + seconds
        while self._lines_window and time.monotonic() + LOOK_SECONDS_AT_LINES < end:
            if self._wake.wait(LOOK_SECONDS_AT_LINES):
                return
            self._is_panel_new(overlay)
        self._wake.wait(max(0, end - time.monotonic()))

    def look(self, overlay: Any) -> bool:
        """True while a screen with items is open. Then the marks are there too, and the list of a shop when no key took its place."""
        self._give_way()
        game = overlay.window_rect(overlay.find_game())
        if part_of_screen(game, BUTTONS) is None:
            return False
        layout, bag_tab, self._is_comparing = self._read_layout(overlay, game)
        if layout is None:
            return False
        self._owners.set_lists_place(None if self._is_comparing else layout.lists_at)
        if not self.is_on:
            self.hide()
            return True
        if (layout, bag_tab) != (self._layout, self._bag_tab):  # the marks are on the items of the other screen or tab
            if layout != self._layout:
                self._hide_list()
            self._hide_marks()
            self._forget_panel()
            self._layout, self._bag_tab, self._looks = layout, bag_tab, 0
        have_items_moved = self._have_items_moved(overlay, game, layout)
        if have_items_moved or self._looks % LOOKS_PER_GRID == 0:
            self._looks = 0
            self._look_at_items(overlay, game, layout)
            self.error = ""
        self._looks += 1
        self._look_at_panel(overlay, game, layout)
        self._show_list_when_free()
        return True

    def hide(self) -> None:
        self._looks, self._seen, self._merchant, self._layout, self._bag_tab = 0, None, None, None, None
        self._are_cards_old = True
        self._hide_windows()

    def _read_layout(self, overlay: Any, game: Area) -> tuple[ScreenLayout | None, str | None, bool]:
        """Reading text costs most, so the same picture is read once. What was not clear is read again."""
        picture = text_picture(overlay.copy_screen(part_of_screen(game, part)) for part in TEXTS)
        if self._text and _is_same(self._text[0], picture, (0, 0, *picture.size), TEXT_PARTS):
            return self._text[1]
        lines = self._reader.read(picture)
        layout, bag_tab = read_layout(lines, self._layout)
        found = layout, bag_tab, is_comparing(lines)
        self._text = (picture, found) if layout and bag_tab else None
        return found

    def _have_items_moved(self, overlay: Any, game: Area, layout: ScreenLayout) -> bool:
        """The first column of each grid is a small picture, and it changes when the player scrolls or sorts."""
        columns = []
        for grid in layout.grids:
            bottom = grid.slot(grid.columns * (grid.rows - 1))[1] + SLOT[1]
            columns.append(overlay.copy_screen(part_of_screen(game, (round(grid.left), round(grid.top), round(grid.left) + SLOT[0], round(bottom)))))
        old, self._first_columns = self._first_columns, columns
        return len(old) != len(columns) or not all(
            _is_same(*pictures, (0, 0, *pictures[1].size), (1, grid.rows)) for *pictures, grid in zip(old, columns, layout.grids)
        )

    def _look_at_items(self, overlay: Any, game: Area, layout: ScreenLayout) -> None:
        area = layout.area()
        screen_area = part_of_screen(game, area)
        picture = overlay.take_picture(screen_area)
        if self._are_cards_old:
            self._are_cards_old = False
            self._cards = self._read_cards()
            self._content = json.dumps([self._cards, self._read_keys()], sort_keys=True)
        cards, answers = self._cards
        grids = [grid for grid in layout.grids if grid.cards != STASH or not self._owners.is_taken(CARD)]  # the card is over the chest
        content = f"{game} {[grid.cards for grid in grids]} {self._content}"
        if self._seen and self._seen[0] == content and _are_same_items(self._seen[1], picture, area, layout.grids):
            return
        seen = {grid.cards: SeenGrid(picture, area, grid, self._assets) for grid in grids}
        merchant = self._merchant = self._merchant_of(seen[STOCK], cards) if STOCK in seen else None
        items = {name: grid.items(self._cards_in(name, cards)) for name, grid in seen.items()}
        self._seen = (content, picture)

        wanted = {card["key"]: mark_over_game(card, answers[card["key"]]) for card in cards}
        marks = [(grid, sure_marks(items[grid.cards], wanted)) for grid in grids]
        self._show_marks(overlay, picture.size, area, marks, screen_area[:2])
        if merchant is None:
            self._hide_list()
            return
        on_screen = {card["key"] for same in items[STOCK].values() for card in same}  # the save still has what you just bought
        self._prepare_list(overlay, game, merchant, [card for card in self._cards_in(STOCK, cards) if card["key"] in on_screen and answers[card["key"]]["reasons"]], answers)

    def _merchant_of(self, stock: SeenGrid, cards: list[dict[str, Any]]) -> str | None:
        sellable = [card for card in cards if card["place"] in SHOP_PLACES]
        return stock.merchant([card for card in sellable if card["merchant"] == self._merchant]) or stock.merchant(sellable)

    def _cards_in(self, grid: str, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if grid == STOCK:
            return [card for card in cards if card["place"] in SHOP_PLACES and card["merchant"] == self._merchant]
        return [card for card in cards if card["place"] == grid and (grid != BAG or self._bag_tab)]

    def _look_at_panel(self, overlay: Any, game: Area, layout: ScreenLayout) -> None:
        """Marks the wanted lines in the details panel. Its text is read once, and only when it stands still."""
        self._panel_area = part_of_screen(game, layout.panel())
        if self._is_panel_new(overlay) or self._read_panel == self._content:
            return
        cards, answers = self._cards
        shown = [card for grid in layout.grids for card in self._cards_in(grid.cards, cards)] + [card for card in cards if card["place"] == "equipped"]
        size = [round(side * READ_ZOOM) for side in PANEL_SIZE]
        lines = [
            (text, *(place / READ_ZOOM for place in places))
            for text, *places in self._reader.read(self._panel.resize(size, Image.Resampling.BICUBIC))
        ]
        self._read_panel = self._content
        marks = panel_marks(lines, shown, answers) if self._bag_tab else []
        self._hide_lines()
        if marks:
            scale = self._panel.width / PANEL_SIZE[0]
            self._lines_window = overlay.OverlayWindow()
            self._lines_window.show(draw_panel_marks(scale, marks), self._panel_area[0] + round(MARK_LEFT * scale), self._panel_area[1])

    def _is_panel_new(self, overlay: Any) -> bool:
        picture = overlay.copy_screen(self._panel_area)
        scale = picture.width / PANEL_SIZE[0]
        if self._panel and _is_same(self._panel, picture, (PANEL_TEXT[0] * scale, 0, PANEL_TEXT[1] * scale, picture.height), PANEL_PARTS):
            return False
        self._forget_panel()
        self._panel = picture
        return True

    def _forget_panel(self) -> None:
        self._hide_lines()
        self._panel, self._read_panel = None, ""

    def _hide_lines(self) -> None:
        if self._lines_window:
            self._lines_window.close()
        self._lines_window = None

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

    def _is_list_in_the_way(self) -> bool:
        return self._is_comparing or self._owners.is_taken(CARD)

    def _give_way(self) -> None:
        if self._is_list_shown and self._is_list_in_the_way():
            self._list_window.hide()
            self._is_list_shown = False

    def _show_list_when_free(self) -> None:
        self._give_way()
        if self._list_window and not self._is_list_shown and not self._is_list_in_the_way():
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
        self._forget_panel()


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


def draw_panel_marks(scale: float, marks: Iterable[PanelMark]) -> Image.Image:
    """The marks at these lines, as high as the panel. They stand a little outside its left edge."""
    width, line_height = round((MARK_RIGHT - MARK_LEFT) * scale), round(LINE_STEP * scale)
    drawn = Image.new("RGBA", (width, round(PANEL_SIZE[1] * scale)))
    for mark in marks:
        drawn.paste(text_mark(mark.kind, round(SLOT[0] * scale), width, line_height, mark.lines), (0, round(mark.top * scale)))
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
