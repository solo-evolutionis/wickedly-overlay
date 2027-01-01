from __future__ import annotations

import json
import threading
import traceback
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode

from PIL import Image, ImageChops, ImageDraw

from .item_card import ScreenReader
from .places import CARD, PlaceOwners, place_on_screen
from .shop_on_screen import COLUMNS, GRID, ROWS, TABS, ShopGrid, is_shop_on_screen, item_area, part_of_shop


LOOK_SECONDS = 1.0
LOOK_SECONDS_IN_SHOP = 0.25
LOOKS_PER_GRID = 4  # the items change less often than the shop closes
SECONDS_AFTER_ERROR = 10.0
TABS_READ_SIZE = (840, 90)
SAME_PLACE = 12  # the world moves a little behind the items
FRAME_COLOUR = "#e9c46a"
FRAME_WIDTH = 4


class ShopWatch:
    """Sees when you trade with a merchant, and shows what is worth a look there. It only reads pictures of the game window."""

    def __init__(
        self,
        *,
        read_shops: Callable[[], tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]],
        read_keys: Callable[[], list[bool]],
        reader: ScreenReader,
        owners: PlaceOwners,
        assets: Path,
        is_on: bool,
        address: str,
        work_dir: Path,
    ) -> None:
        self._read_shops = read_shops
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
        self._seen: tuple[str, Image.Image] | None = None
        self._pictures: dict[str, Image.Image] = {}
        self._list_window: Any = None
        self._frame_window: Any = None
        self._is_list_shown = False
        self.is_on = is_on
        self.error = ""

    def start(self) -> None:
        threading.Thread(target=self._loop, name="shop-watch", daemon=True).start()

    def stop(self) -> None:
        self._is_stopped = True
        self._wake.set()

    def save_was_read(self) -> None:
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
        """True while a shop is on the screen. Then the frames of this shop are there too, and its list when no key took the place."""
        self._give_way()
        game = overlay.window_rect(overlay.find_game())
        if (tabs := part_of_shop(game, TABS)) is None:
            return False
        if not is_shop_on_screen(self._reader.read(overlay.copy_screen(tabs).resize(TABS_READ_SIZE))):
            return False
        self._owners.set_shop(True)
        if not self.is_on:
            self.hide()
            return True
        if self._looks % LOOKS_PER_GRID == 0:
            self._look_at_items(overlay, game)
            self.error = ""
        self._looks += 1
        self._show_list_when_free()
        return True

    def hide(self) -> None:
        self._looks, self._seen, self._merchant = 0, None, None
        self._hide_windows()

    def _look_at_items(self, overlay: Any, game: tuple[int, int, int, int]) -> None:
        picture = overlay.take_picture(part_of_shop(game, GRID))
        cards, answers = self._read_shops()
        content = json.dumps([game, cards, answers, self._read_keys()], sort_keys=True)
        if self._seen and self._seen[0] == content and _is_same_grid(self._seen[1], picture):
            return
        grid = ShopGrid(picture, self._assets)
        known = [card for card in cards if card["merchant"] == self._merchant]
        merchant = self._merchant = grid.merchant(known) or grid.merchant(cards)
        self._seen = (content, picture)
        if merchant is None:
            self._hide_windows()
            return
        sold = [card for card in cards if card["merchant"] == merchant]
        items = grid.items(sold)
        self._show_frames(overlay, game, picture.size, [place for place, same in items.items() if any(answers[card["key"]]["reasons"] for card in same)])
        on_screen = {card["key"] for same in items.values() for card in same}  # the save still has what you just bought
        self._prepare_list(overlay, game, merchant, [card for card in sold if card["key"] in on_screen and answers[card["key"]]["reasons"]], answers)

    def _show_frames(self, overlay: Any, game: tuple[int, int, int, int], size: tuple[int, int], places: list[int]) -> None:
        if not places:
            if self._frame_window:
                self._frame_window.hide()
            return
        self._frame_window = self._frame_window or overlay.OverlayWindow()
        left, top, _right, _bottom = part_of_shop(game, GRID)
        self._frame_window.show(draw_frames(size, places), left, top)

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

    def _hide_windows(self) -> None:
        for window in (self._list_window, self._frame_window):
            if window:
                window.close()
        self._list_window = self._frame_window = None
        self._is_list_shown = False


def draw_frames(size: tuple[int, int], places: list[int]) -> Image.Image:
    """A gold frame around each of these places in the grid."""
    scale = size[0] / (GRID[2] - GRID[0])
    frames = Image.new("RGBA", size)
    draw = ImageDraw.Draw(frames)
    for place in places:
        draw.rectangle([round(edge * scale) for edge in item_area(place)], outline=FRAME_COLOUR, width=round(FRAME_WIDTH * scale))
    return frames


def _is_same_grid(old: Image.Image, new: Image.Image) -> bool:
    if old.size != new.size:
        return False
    change = ImageChops.difference(old, new).convert("L").resize((COLUMNS, ROWS), Image.Resampling.BOX)
    return change.getextrema()[1] < SAME_PLACE
