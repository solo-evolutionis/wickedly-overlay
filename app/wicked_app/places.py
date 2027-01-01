from __future__ import annotations

import threading
import time
from typing import Callable, Hashable, NamedTuple


DESIGN_HEIGHT = 1080  # everything over the game has its normal size on a screen of this height
MARGIN = 24
LIST_SECONDS = 30
Area = tuple[int, int, int, int]


class Place(NamedTuple):
    """A part of the screen, in pixels of a screen of DESIGN_HEIGHT. A picture in it can never be higher."""

    edge: str
    top: int
    bottom: int
    grows: str = "down"

    @property
    def height(self) -> int:
        return self.bottom - self.top


LISTS = Place("left", 250, 800)
CARD = Place("right", 230, 820)  # in a shop and in the inventory the lists come here too, because your bag is at the left
PICKUPS = Place("right", 840, 1040, "up")


def card_scale(area: Area) -> float:
    return (area[3] - area[1]) / DESIGN_HEIGHT


def place_on_screen(place: Place, area: Area, size: tuple[int, int]) -> tuple[int, int]:
    """The left top corner of a picture of this size, on a game window of any shape."""
    left, top, right, _bottom = area
    width, height = size
    scale = card_scale(area)
    margin = round(MARGIN * scale)
    return (
        left + margin if place.edge == "left" else right - margin - width,
        top + (round(place.top * scale) if place.grows == "down" else round(place.bottom * scale) - height),
    )


class PlaceOwners:
    """What the player opened with a key. Each place has one owner: the newest key wins, and wins over what comes by itself."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._lock = threading.Lock()  # every list and card looks from its own thread
        self._homes: dict[Hashable, Place] = {}  # the newest last
        self._lists_at: Place | None = LISTS
        self._list_since = 0.0
        self.tell_change: Callable[[], None] = lambda: None

    def is_open(self, owner: Hashable) -> bool:
        return owner in self._homes

    def is_list_open(self) -> bool:
        with self._lock:
            return LISTS in self._homes.values()

    def is_taken(self, place: Place) -> bool:
        with self._lock:
            return any(self._place_now(home) == place for home in self._homes.values())

    def place_now(self, home: Place) -> Place | None:
        """None when the screen of the game has no room for it."""
        with self._lock:
            return self._place_now(home)

    def open(self, owner: Hashable, home: Place) -> None:
        with self._lock:
            if self._place_now(home) is None:
                return
            self._homes.pop(owner, None)
            self._homes[owner] = home
            self._keep_one_per_place()
            if home == LISTS:
                self._list_since = self._now()
        self.tell_change()

    def close(self, owner: Hashable) -> None:
        with self._lock:
            was_open = self._homes.pop(owner, None) is not None
        if was_open:
            self.tell_change()

    def toggle(self, owner: Hashable, home: Place) -> None:
        if self.is_open(owner):
            self.close(owner)
        else:
            self.open(owner, home)

    def close_old_list(self, owner: Hashable) -> None:
        """In a shop and in the inventory a list stays open. Its time starts again when you leave them."""
        if self._lists_at == LISTS and self._now() - self._list_since >= LIST_SECONDS:
            self.close(owner)

    def set_lists_place(self, place: Place | None) -> None:
        """Where the open screen of the game leaves room for a list. None closes the list."""
        with self._lock:
            if place == self._lists_at:
                return
            self._lists_at = place
            self._list_since = self._now()
            self._keep_one_per_place()

    def _place_now(self, home: Place) -> Place | None:
        return self._lists_at if home == LISTS else home

    def _keep_one_per_place(self) -> None:
        newest = {place: owner for owner, home in self._homes.items() if (place := self._place_now(home))}
        self._homes = {owner: home for owner, home in self._homes.items() if newest.get(self._place_now(home)) == owner}
