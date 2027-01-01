from __future__ import annotations

import json
import re
from collections import Counter
from difflib import get_close_matches
from functools import lru_cache
from itertools import takewhile
from operator import itemgetter, mul
from pathlib import Path
from typing import Any, Callable, Iterable, NamedTuple

from PIL import Image, ImageStat

from .game_ui import PLACE_IN_CANVAS
from .item_card import Line
from .places import CARD, Area, Place


# Everything on the screen of the game, in pixels of a picture of 2000 x 1125.
SHAPE = (2000, 1125)
BAG_TAB = (95, 120, 545, 160)
BUTTONS = (90, 1036, 720, 1080)
COMPARE_TITLE = (1535, 194, 1715, 228)  # of the item that you wear, when the player compares an item in a shop
TEXTS = (BAG_TAB, BUTTONS, COMPARE_TITLE)
READ_ZOOM = 1.5
SLOT = (80, 83)
SLOT_STEP = (89.6, 97.8)
PICTURE_MIDDLE = (40.2, 41.3)  # of an item picture, from the left top of its slot
CANVAS_SIZE = 96  # a picture in the game files, with the clear part around it
ITEM_SIZE = 84  # the part of it that no other item covers
GRID_MARGIN = 10
PANEL_SIZE = (447, 815)  # as wide as the details panel of every item, and down to the buttons
PANEL_TOP = 215

CANVAS_PIXELS = 512  # of nearly every picture in the game files
SMALL = 21  # small pictures are enough to tell items apart, and fast
NUDGES = ((0, 0), (0, -1.5), (0, 1.5))
LEAST_DETAIL = 8  # an empty place shows only the dim world behind it
LEAST_BLUE = 18  # behind a magical item, more blue than red
LEAST_AROUND = 8  # so many points must be clear to see the colour behind an item
SAME_ITEM = 0.82
SAME_SHOP = 0.6
SHOP_LEAD = 0.1  # how much better the shop must fit than the next one
LEAST_KNOWN = 0.5
LEAST_TAB = 3  # letters; a class has a button to unequip too, but no name of a bag tab
LEAST_ITEMS = 2  # enough to know a shop whose other items were just sold
SAME_BUTTON = 0.85  # the text reader can miss a letter, but "equip" is not "unequip"
SAME_TAB = 0.7

Card = dict[str, Any]
Icon = tuple[Callable[[bytes], tuple[int, ...]], list[float], float, list[int]]


class ItemGrid(NamedTuple):
    """Slots of the same size next to each other. The first one is at the left top."""

    cards: str
    left: float
    top: float
    columns: int
    rows: int

    def slot(self, place: int) -> tuple[float, float]:
        row, column = divmod(place, self.columns)
        return self.left + column * SLOT_STEP[0], self.top + row * SLOT_STEP[1]


class ScreenLayout(NamedTuple):
    """One screen of the game that shows items. Above the bag stands the name of its tab, and one of its buttons is in the line at the bottom left."""

    buttons: tuple[str, ...]
    grids: tuple[ItemGrid, ...]
    panel_left: int
    lists_at: Place | None  # where F7 and F8 cover no slot and no panel

    def area(self) -> Area:
        """The part of the screen with all its items."""
        corners = [corner for grid in self.grids for corner in (grid.slot(0), grid.slot(grid.columns * grid.rows - 1))]
        lefts, tops = zip(*corners)
        return (
            round(min(lefts)) - GRID_MARGIN,
            round(min(tops)) - GRID_MARGIN,
            round(max(lefts)) + SLOT[0] + GRID_MARGIN,
            round(max(tops)) + SLOT[1] + GRID_MARGIN,
        )

    def panel(self) -> Area:
        return self.panel_left, PANEL_TOP, self.panel_left + PANEL_SIZE[0], PANEL_TOP + PANEL_SIZE[1]


STOCK, BAG, SOLD, STASH = "stock", "bag", "sold", "stash"  # the last three are also the place of their cards
OWN_BAG = ItemGrid(BAG, 101.5, 218.5, 5, 7)
SHOP = ScreenLayout(("buyback",), (ItemGrid(STOCK, 596.2, 216.5, 5, 7), OWN_BAG), 1060, CARD)  # the button opens the other tab
BUYBACK = ScreenLayout(("stock",), (ItemGrid(SOLD, 596.2, 216.5, 5, 7), OWN_BAG), 1060, CARD)
INVENTORY = ScreenLayout(("unequip",), (OWN_BAG._replace(top=217.5),), 558, CARD)
CHEST = ScreenLayout(("transfer", "deposit"), (ItemGrid(STASH, 1462.7, 219.7, 5, 8), OWN_BAG), 933, None)
LAYOUTS = (SHOP, BUYBACK, INVENTORY, CHEST)
BAG_TABS = ("equipment", "other")  # the other tabs were never seen


def part_of_screen(game: Area, part: Area) -> Area | None:
    """A part of the game in screen pixels. None when the game is not 16:9, because then the places are not known."""
    left, top, right, bottom = game
    scale = (bottom - top) / SHAPE[1]
    if abs((right - left) - SHAPE[0] * scale) > 2:
        return None
    return round(left + part[0] * scale), round(top + part[1] * scale), round(left + part[2] * scale), round(top + part[3] * scale)


def text_picture(pictures: Iterable[Image.Image]) -> Image.Image:
    """The pictures of all TEXTS in one, because reading one picture is faster than three."""
    parts = [
        picture.resize((round((area[2] - area[0]) * READ_ZOOM), round((area[3] - area[1]) * READ_ZOOM)), Image.Resampling.BICUBIC)
        for picture, area in zip(pictures, TEXTS)
    ]
    joined = Image.new("RGB", (max(part.width for part in parts), sum(part.height for part in parts)))
    top = 0
    for part in parts:
        joined.paste(part, (0, top))
        top += part.height
    return joined


def _text_top(text: Area) -> float:
    """Where this text starts in the text picture."""
    return sum((area[3] - area[1]) * READ_ZOOM for area in TEXTS[: TEXTS.index(text)])


def is_comparing(lines: Iterable[Line]) -> bool:
    """If the game shows the item that you wear next to the other one. It stands where the lists are."""
    words = [text.casefold() for text, _left, top, _height in lines if top >= _text_top(COMPARE_TITLE)]
    return bool(get_close_matches("equipped", words, 1, SAME_BUTTON))


def read_layout(lines: Iterable[Line], open_layout: ScreenLayout | None = None) -> tuple[ScreenLayout | None, str | None]:
    """The open screen and the open tab of the bag, from the lines in the text picture. None for what the app does not know.

    An empty slot can have no button. Then the screen that was open is still open.
    """
    border, end = _text_top(BUTTONS), _text_top(COMPARE_TITLE)
    lines = [(text.casefold(), top) for text, _left, top, _height in lines if top < end]
    buttons = re.findall(r"[a-z]+", " ".join(text for text, top in lines if top >= border))
    tab = re.sub(r"[^a-z]", "", "".join(text for text, top in lines if top < border).replace("0", "o"))
    if len(tab) < LEAST_TAB:
        return None, None
    layout = next((layout for layout in LAYOUTS if any(get_close_matches(button, buttons, 1, SAME_BUTTON) for button in layout.buttons)), open_layout)
    return layout, next(iter(get_close_matches(tab, BAG_TABS, 1, SAME_TAB)), None)


class SeenGrid:
    """One picture of the items in a grid. The picture shows the whole area of the layout."""

    def __init__(self, picture: Image.Image, area: Area, grid: ItemGrid, assets: Path) -> None:
        self._assets = assets
        self._picture = picture.convert("RGB")
        self._area = area
        self._grid = grid
        self._scale = picture.width / (area[2] - area[0])
        self._icons: dict[str, Icon | None] = {}
        self._fits: dict[tuple[int, str], float] = {}
        self._places: dict[int, list[bytes]] = {}
        for place in range(grid.columns * grid.rows):
            views = [self._small(place, across, down) for across, down in NUDGES]
            if ImageStat.Stat(views[0].convert("L")).stddev[0] >= LEAST_DETAIL:
                self._places[place] = [view.tobytes() for view in views]

    def merchant(self, cards: Iterable[Card]) -> str | None:
        """The merchant whose items have the same pictures as the items on the screen."""
        images: dict[str, set[str]] = {}
        for card in cards:
            if card["image"] and self._icon(card["image"]):
                images.setdefault(card["merchant"], set()).add(card["image"])
        scores = self._scores(images)
        best, *others = sorted(scores, key=scores.get, reverse=True) or [None]
        if best and scores[best] >= max([SAME_SHOP, *(scores[other] + SHOP_LEAD for other in others)]):
            return best
        return self._merchant_of_the_first_items(images)

    def _merchant_of_the_first_items(self, images: dict[str, set[str]]) -> str | None:
        """Items that you buy leave the screen before they leave the save. The items that are left move to the first places."""
        known = {
            merchant: sum(1 for _ in takewhile(lambda place: any(self._fit(place, image) >= SAME_ITEM for image in sold), sorted(self._places)))
            for merchant, sold in images.items()
        }
        most = max(known.values(), default=0)
        best = [merchant for merchant, count in known.items() if count == most]
        return best[0] if most >= LEAST_ITEMS and len(best) == 1 else None

    def _scores(self, images: dict[str, set[str]]) -> dict[str, float]:
        """How much of the stock of each merchant is on the screen. What shines through the empty places does not matter."""
        best = {image: max((self._fit(place, image) for place in self._places), default=0) for image in set().union(*images.values())}
        return {merchant: sum(best[image] for image in sold) / len(sold) for merchant, sold in images.items()}

    def items(self, cards: Iterable[Card]) -> dict[int, list[Card]]:
        """The cards that each place can be. Items that look the same share their places. A place that is not sure is left out.

        Items stand next to each other from the first place. When few of them are known, the grid is scrolled, and what looks known is chance.
        """
        by_image: dict[str, list[Card]] = {}
        for card in cards:
            if card["image"]:
                by_image.setdefault(card["image"], []).append(card)
        places: dict[tuple[str, ...], list[int]] = {}
        for place in self._places:
            if images := tuple(image for image in by_image if self._fit(place, image) >= SAME_ITEM):
                places.setdefault(images, []).append(place)
        found: dict[int, list[Card]] = {}
        for images, same_places in places.items():
            found |= self._with_their_colour(same_places, [card for image in images for card in by_image[image]])
        is_known = bool(found) and len(found) >= (max(found) + 1) * LEAST_KNOWN
        return dict(sorted(found.items())) if is_known else {}

    def _with_their_colour(self, places: list[int], cards: list[Card]) -> dict[int, list[Card]]:
        """The blue behind a magical item tells it from its twin. A blue world can do the same, so the numbers must be right too."""
        magical = [card for card in cards if card["rarity"] == "magical"]
        others = [card for card in cards if card["rarity"] != "magical"]
        blue = {place: self._is_blue(place, cards[0]["image"]) for place in places}
        if None in blue.values() or len(places) != len(cards) or sum(blue.values()) != len(magical):
            return {place: cards for place in places}
        return {place: magical if blue[place] else others for place in places}

    def _is_blue(self, place: int, image: str) -> bool | None:
        pixels = self._places[place][0]
        blues = sorted(pixels[start + 2] - pixels[start] for start in self._icon(image)[3])
        return blues[len(blues) // 2] >= LEAST_BLUE if len(blues) >= LEAST_AROUND else None

    def _small(self, place: int, across: float, down: float) -> Image.Image:
        left, top = self._grid.slot(place)
        left += PICTURE_MIDDLE[0] - ITEM_SIZE / 2 + across - self._area[0]
        top += PICTURE_MIDDLE[1] - ITEM_SIZE / 2 + down - self._area[1]
        box = [edge * self._scale for edge in (left, top, left + ITEM_SIZE, top + ITEM_SIZE)]
        return self._picture.resize((SMALL, SMALL), Image.Resampling.BOX, box=box)

    def _icon(self, image: str) -> Icon | None:
        if image not in self._icons:
            path = self._assets / image
            self._icons[image] = _read_icon(path, path.stat().st_mtime_ns) if path.is_file() else None
        return self._icons[image]

    def _fit(self, place: int, image: str) -> float:
        """How much the place looks like the picture, from -1 to 1. Light and dark do not matter."""
        if (place, image) not in self._fits:
            icon = self._icon(image)
            self._fits[place, image] = max(_likeness(pixels, icon) for pixels in self._places[place]) if icon else -1.0
        return self._fits[place, image]


def sure_marks(found: dict[int, list[Card]], marks: dict[str, str | None]) -> dict[int, str]:
    """The mark of each place. Items that look the same get one only when they all have it, and when none of them is new to the app."""
    keys = {place: tuple(card["key"] for card in cards) for place, cards in found.items()}
    times = Counter(keys.values())
    sure = {}
    for place, same in keys.items():
        answers = {marks[key] for key in same}
        if len(answers) == 1 and None not in answers and times[same] <= len(same):
            sure[place] = answers.pop()
    return sure


def _likeness(pixels: bytes, icon: Icon) -> float:
    pick, colours, strength, _around = icon
    seen = pick(pixels)
    seen_strength = (sum(map(mul, seen, seen)) - sum(seen) ** 2 / len(seen)) ** 0.5
    return sum(map(mul, seen, colours)) / (strength * seen_strength or 1)


@lru_cache(maxsize=1024)
def _read_icon(path: Path, _changed: int) -> Icon | None:
    """A small picture of an item, ready to compare. Its clear parts do not count, and the corner with the level or number neither."""
    with Image.open(path) as picture:
        centred = ((CANVAS_PIXELS - picture.width) // 2, (CANVAS_PIXELS - picture.height) // 2, CANVAS_PIXELS, CANVAS_PIXELS)
        left, top, width, height = json.loads(picture.info.get(PLACE_IN_CANVAS, "null")) or centred
        canvas = Image.new("RGBA", (width, height))
        canvas.paste(picture.convert("RGBA"), (left, top))
    side = (1 - ITEM_SIZE / CANVAS_SIZE) / 2
    small = canvas.resize((SMALL, SMALL), Image.Resampling.BOX, box=(width * side, height * side, width * (1 - side), height * (1 - side)))
    corner = SMALL * 0.62
    pixels = [(index, index % SMALL, index // SMALL, small.getpixel((index % SMALL, index // SMALL))) for index in range(SMALL * SMALL)]
    shown = [(index, colour) for index, x, y, colour in pixels if colour[3] > 200 and not (x > corner and y > corner)]
    if len(shown) < SMALL:
        return None
    colours = [value for _index, colour in shown for value in colour[:3]]
    average = sum(colours) / len(colours)
    colours = [value - average for value in colours]
    around = [index * 3 for index, x, y, colour in pixels if colour[3] < 5 and 2 < x < SMALL - 3 and 2 < y < SMALL - 3 and not (x > corner and y > corner)]
    return itemgetter(*(index * 3 + part for index, _colour in shown for part in range(3))), colours, sum(map(mul, colours, colours)) ** 0.5, around
