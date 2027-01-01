from __future__ import annotations

from collections import Counter
from functools import lru_cache
from itertools import takewhile
from operator import itemgetter, mul
from pathlib import Path
from typing import Any, Callable, Iterable

from PIL import Image, ImageStat


# The places in the shop of the game, in pixels of a picture of 2000 x 1125. They are the same for every merchant.
SHAPE = (2000, 1125)
TABS = (560, 145, 1120, 205)
GRID = (586, 205, 1046, 905)
COLUMNS, ROWS = 5, 7
FIRST_ITEM = (636, 259)  # the middle of the first item
ITEM_STEP = (89.6, 97.8)
ITEM_SIZE = 84
ICON_SCALE = 0.187  # from the picture in the game files to the picture in the shop

TAB_NAMES = {"stock", "buyback"}  # only a shop has both. The name of the merchant is not on the screen
SMALL = 21  # small pictures are enough to tell items apart, and fast
NUDGES = [(across, down) for across in (0, -4, 4) for down in (-2, 2, 6, -6, 10)]  # not every picture is exactly in the middle
QUICK_NUDGES = 5  # only up and down, enough to tell shops apart
LEAST_DETAIL = 8  # an empty place shows only the dim world behind it
LEAST_BLUE = 18  # behind a magical item, more blue than red
SAME_ITEM = 0.6
SAME_SHOP = 0.6
SHOP_LEAD = 0.1  # how much better the shop must fit than the next one
LEAST_ITEMS = 2  # enough to know a shop whose other items were just sold

Area = tuple[int, int, int, int]
Icon = tuple[Callable[[bytes], tuple[int, ...]], list[float], float, list[int]]


def part_of_shop(game: Area, part: Area) -> Area | None:
    """A part of the shop in screen pixels. None when the game is not 16:9, because then the places are not known."""
    left, top, right, bottom = game
    scale = (bottom - top) / SHAPE[1]
    if abs((right - left) - SHAPE[0] * scale) > 2:
        return None
    return round(left + part[0] * scale), round(top + part[1] * scale), round(left + part[2] * scale), round(top + part[3] * scale)


def is_shop_on_screen(lines: Iterable[tuple[str, int, int]]) -> bool:
    return TAB_NAMES <= {word for text, _left, _top in lines for word in text.casefold().split()}


def item_area(place: int) -> tuple[float, float, float, float]:
    """One item, from the left top of the grid."""
    row, column = divmod(place, COLUMNS)
    left = FIRST_ITEM[0] - GRID[0] + column * ITEM_STEP[0] - ITEM_SIZE / 2
    top = FIRST_ITEM[1] - GRID[1] + row * ITEM_STEP[1] - ITEM_SIZE / 2
    return left, top, left + ITEM_SIZE, top + ITEM_SIZE


class ShopGrid:
    """One picture of the stock in the shop on the screen."""

    def __init__(self, picture: Image.Image, assets: Path) -> None:
        self._assets = assets
        self._picture = picture.convert("RGB")
        self._scale = picture.width / (GRID[2] - GRID[0])
        self._fits: dict[tuple[int, str], float] = {}
        self._places: list[list[bytes]] = []
        for place in range(COLUMNS * ROWS):
            views = [self._small(place, across, down) for across, down in NUDGES]
            if ImageStat.Stat(views[0].convert("L")).stddev[0] < LEAST_DETAIL:
                break
            self._places.append([view.tobytes() for view in views])

    def merchant(self, cards: Iterable[dict[str, Any]]) -> str | None:
        """The merchant whose items have the same pictures as the items on the screen."""
        images: dict[str, set[str]] = {}
        for card in cards:
            if card["image"] and _icon(self._assets / card["image"]):
                images.setdefault(card["merchant"], set()).add(card["image"])
        nearest = sorted(images, key=self._scores(images, self._quick_fit).get, reverse=True)[:2]
        scores = self._scores({merchant: images[merchant] for merchant in nearest}, self._fit)
        best = max(scores, key=scores.get, default=None)
        others = [score for merchant, score in scores.items() if merchant != best]
        if best and scores[best] >= max([SAME_SHOP, *(score + SHOP_LEAD for score in others)]):
            return best
        return self._merchant_of_the_first_items(images)

    def _merchant_of_the_first_items(self, images: dict[str, set[str]]) -> str | None:
        """Items that you buy leave the screen before they leave the save. The items that are left move to the first places."""
        known = {
            merchant: sum(1 for _ in takewhile(lambda place: any(self._fit(place, image) >= SAME_ITEM for image in sold), range(len(self._places))))
            for merchant, sold in images.items()
        }
        most = max(known.values(), default=0)
        best = [merchant for merchant, count in known.items() if count == most]
        return best[0] if most >= LEAST_ITEMS and len(best) == 1 else None

    def _scores(self, images: dict[str, set[str]], read_fit: Callable[[int, str], float]) -> dict[str, float]:
        """How much of the stock of each merchant is on the screen. What shines through the empty places does not matter."""
        places = range(len(self._places))
        best = {image: max((read_fit(place, image) for place in places), default=0) for image in set().union(*images.values())}
        return {merchant: sum(best[image] for image in sold) / len(sold) for merchant, sold in images.items()}

    def items(self, cards: Iterable[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
        """The items at each place. Items that look the same share their places. A place that is not sure is left out."""
        by_image: dict[str, list[dict[str, Any]]] = {}
        for card in cards:
            if card["image"]:
                by_image.setdefault(card["image"], []).append(card)
        fits = sorted(((self._fit(place, image), place, image) for place in range(len(self._places)) for image in by_image), reverse=True)
        left = Counter({image: len(same) for image, same in by_image.items()})
        found: dict[int, list[dict[str, Any]]] = {}
        for fit, place, image in fits:
            if fit < SAME_ITEM:
                break
            if place not in found and left[image]:
                left[image] -= 1
                found[place] = self._with_this_colour(place, by_image[image])
        return found

    def _with_this_colour(self, place: int, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len({card["rarity"] == "common" for card in cards}) == 1:
            return cards
        pixels = self._small(place, 0, 0).tobytes()
        blues = sorted(pixels[start + 2] - pixels[start] for start in _icon(self._assets / cards[0]["image"])[3])
        is_common = not blues or blues[len(blues) // 2] < LEAST_BLUE
        return [card for card in cards if (card["rarity"] == "common") == is_common]

    def _small(self, place: int, across: int, down: int) -> Image.Image:
        left, top, right, bottom = item_area(place)
        box = [(edge + nudge) * self._scale for edge, nudge in zip((left, top, right, bottom), (across, down, across, down))]
        return self._picture.resize((SMALL, SMALL), Image.Resampling.BOX, box=box)

    def _quick_fit(self, place: int, image: str) -> float:
        icon = _icon(self._assets / image)
        return max(_likeness(view, icon) for view in self._places[place][:QUICK_NUDGES]) if icon else -1.0

    def _fit(self, place: int, image: str) -> float:
        """How much the place looks like the picture, from -1 to 1. Light and dark do not matter."""
        if (place, image) not in self._fits:
            icon = _icon(self._assets / image)
            self._fits[place, image] = max(_likeness(pixels, icon) for pixels in self._places[place]) if icon else -1.0
        return self._fits[place, image]


def _likeness(pixels: bytes, icon: Icon) -> float:
    pick, colours, strength, _around = icon
    seen = pick(pixels)
    seen_strength = (sum(map(mul, seen, seen)) - sum(seen) ** 2 / len(seen)) ** 0.5
    return sum(map(mul, seen, colours)) / (strength * seen_strength or 1)


@lru_cache(maxsize=1024)
def _icon(path: Path) -> Icon | None:
    """A small picture of an item, ready to compare. Its clear parts do not count, and the corner with the level or number neither."""
    if not path.is_file():
        return None
    side = round(ITEM_SIZE / ICON_SCALE)
    with Image.open(path) as picture:
        whole = Image.new("RGBA", (side, side))
        whole.paste(picture.convert("RGBA"), ((side - picture.width) // 2, (side - picture.height) // 2))
    small = whole.resize((SMALL, SMALL), Image.Resampling.BOX)
    corner = SMALL * 0.62
    pixels = [(index, index % SMALL, index // SMALL, small.getpixel((index % SMALL, index // SMALL))) for index in range(SMALL * SMALL)]
    shown = [(index, colour) for index, x, y, colour in pixels if colour[3] > 200 and not (x > corner and y > corner)]
    if len(shown) < SMALL:
        return None
    colours = [value for _index, colour in shown for value in colour[:3]]
    average = sum(colours) / len(colours)
    colours = [value - average for value in colours]
    around = [index * 3 for index, x, y, colour in pixels if colour[3] < 5 and 2 < x < SMALL - 3 and 2 < y < SMALL - 3]
    return itemgetter(*(index * 3 + part for index, _colour in shown for part in range(3))), colours, sum(map(mul, colours, colours)) ** 0.5, around
