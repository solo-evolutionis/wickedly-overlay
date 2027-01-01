from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import threading
import time
import traceback
from difflib import get_close_matches
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlencode

from PIL import Image

from .pickups import OWN_PLACES
from .places import CARD, PlaceOwners, place_on_screen


LOOK_SECONDS = 0.05
LOOK_SECONDS_OUTSIDE_GAME = 0.5
FOLLOW_SECONDS = 0.1
READ_HEIGHT = 1440  # enough for the text, and faster than a 4K picture
READ_TIMEOUT_SECONDS = 10
SAME_NAME = 0.88  # the text reader can miss a letter
SHORTEST_NAME_IN_A_LINE = 6
Line = tuple[str, int, int, int]  # text, left, top, height


def find_item(lines: list[Line], cards: Iterable[dict[str, Any]], pointer: tuple[int, int]) -> dict[str, Any] | None:
    """The gear whose name is on the screen.

    Several can match: the game shows your worn item for comparison, and items can share a name.
    The one with most of its enchantments on the screen wins, then an item that you do not wear, then the nearest name.
    """
    by_name: dict[str, list[dict[str, Any]]] = {}
    for card in cards:
        if _can_be_shown(card):
            by_name.setdefault(plain_text(card["name"]), []).append(card)
    screen = " ".join(plain_text(text) for text, *_place in lines)
    words, numbers = _without_numbers(screen), set(re.findall(r"\d+", screen))

    def fit(match: tuple[dict[str, Any], int, int]) -> tuple[float, bool, float]:
        card, left, top = match
        shown = 0.0
        for effect in card["effects"]:
            text = plain_text(effect["text"])
            if _without_numbers(text) in words:
                shown += 1 + 0.5 * (set(re.findall(r"\d+", text)) <= numbers)
        return shown, card["place"] != "equipped", -((left - pointer[0]) ** 2 + (top - pointer[1]) ** 2)

    matches = [(card, left, top) for text, left, top, _height in lines if (name := _name_in(plain_text(text), by_name)) for card in by_name[name]]
    return max(matches, key=fit)[0] if matches else None


def _can_be_shown(card: dict[str, Any]) -> bool:
    return bool(card["slot"] or card["effects"]) and card["place"] != "later"


def last_pickup(cards: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    new = [card for card in cards if card["newAt"] is not None and card["place"] in OWN_PLACES and card["slot"] and card["effects"]]
    return max(new, key=lambda card: card["newAt"], default=None)


def plain_text(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", text.casefold()).split())


def _without_numbers(text: str) -> str:
    return " ".join(re.sub(r"\d+|\bx\b", " ", text).split())  # the app writes X for a number that it does not know


def _name_in(line: str, names: Iterable[str]) -> str | None:
    if line in names:
        return line
    inside = [name for name in names if len(name) >= SHORTEST_NAME_IN_A_LINE and f" {name} " in f" {line} "]
    return max(inside, key=len) if inside else next(iter(get_close_matches(line, names, 1, SAME_NAME)), None)


class ScreenReader:
    """The text recognition of Windows. One hidden PowerShell stays open, because starting it takes longest."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._one_at_a_time = threading.Lock()
        self._is_closed = False

    def start(self) -> None:
        if self._process and self._process.poll() is None:
            return
        script = Path(__file__).with_name("read_screen_text.ps1")
        self._process = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def read(self, picture: Any) -> list[Line]:
        content = io.BytesIO()
        picture.convert("RGB").save(content, "JPEG", quality=90)
        with self._one_at_a_time:
            return self._read(content)

    def _read(self, content: io.BytesIO) -> list[Line]:
        if self._is_closed:
            return []
        self.start()
        watchdog = threading.Timer(READ_TIMEOUT_SECONDS, self._process.kill)
        watchdog.start()
        try:
            self._process.stdin.write(base64.b64encode(content.getvalue()).decode() + "\n")
            self._process.stdin.flush()
            answer = self._process.stdout.readline()
        finally:
            watchdog.cancel()
        if not answer:
            raise RuntimeError("Windows could not read the text on the screen")
        return [tuple(line) for line in json.loads(answer)]

    def close(self) -> None:
        self._is_closed = True
        if self._process:
            self._process.kill()


class ItemCard:
    """F9 opens the card of the item that the game shows, and the card follows you to the next item. F9 again closes it."""

    def __init__(
        self,
        *,
        read_cards: Callable[[], list[dict[str, Any]]],
        read_answers: Callable[[], dict[str, Any]],
        reader: ScreenReader,
        owners: PlaceOwners,
        is_on: bool,
        address: str,
        work_dir: Path,
    ) -> None:
        self._read_cards = read_cards
        self._read_answers = read_answers
        self._address = address
        self._work_dir = work_dir
        self._reader = reader
        self._owners = owners
        self._pictures: dict[str, bytes] = {}
        self._wake = threading.Event()
        self._is_stopped = False
        self.is_on = is_on
        self.error = ""

    def start(self) -> None:
        for work in (self._draw_loop, self._show_loop):
            threading.Thread(target=work, name="item-card", daemon=True).start()

    def stop(self) -> None:
        self._is_stopped = True
        self._wake.set()

    def save_was_read(self) -> None:
        self._wake.set()

    def _draw_loop(self) -> None:
        from . import overlay  # needs Windows

        overlay.use_real_pixels()
        while not self._is_stopped:
            self._wake.wait()
            self._wake.clear()
            try:
                self.draw_in_advance()
            except Exception as error:  # the next save must get a new chance
                traceback.print_exc()
                self.error = f"The item cards could not be drawn. ({error})"

    def draw_in_advance(self) -> None:
        """Draw every card that is new or changed, your own items first."""
        from . import overlay  # needs Windows

        if not self.is_on or (game := overlay.find_game()) is None:
            return
        scale = overlay.card_scale(overlay.window_rect(game))
        cards, answers = self._read_cards(), self._read_answers()
        shown = sorted(filter(_can_be_shown, cards), key=lambda card: card["place"] not in OWN_PLACES)
        contents = {self._content(card, "found", scale, answers): card for card in shown}
        missing = [content for content in contents if content not in self._pictures]
        work_dir = self._work_dir / "advance"
        for start in range(0, len(missing), overlay.SHEET_CARDS):
            if self._is_stopped or not self.is_on:
                return
            part = missing[start : start + overlay.SHEET_CARDS]
            query = urlencode({"look": "found", "sheet": 1, "height": CARD.height, "card": [contents[content]["key"] for content in part]}, doseq=True)
            pictures = overlay.draw_sheet(f"{self._address}/overlay?{query}", work_dir, scale, len(part))
            self._pictures.update(zip(part, map(_as_png, pictures)))
        last = last_pickup(cards)
        self._draw(overlay, last, "last", scale, answers, work_dir)
        wanted = {*contents, self._content(last, "last", scale, answers)}
        for content in list(self._pictures):  # F9 can add a picture on its own thread at this moment
            if content not in wanted:
                self._pictures.pop(content, None)

    def _show_loop(self) -> None:
        from . import overlay  # needs Windows

        overlay.use_real_pixels()
        key = overlay.HotKey(overlay.VK_F9)
        window = shown = None
        next_look = 0.0
        is_warm = False
        while not self._is_stopped:
            is_in_game = self.is_on and overlay.is_game_in_front()
            if not key.listen(is_in_game):
                self.error = "Another program uses F9."
            is_pressed = key.was_pressed()
            try:
                if is_in_game and not is_warm:  # the first reading is slow, so do it before the player asks
                    is_warm = True
                    self._wake.set()
                    self._reader.read(Image.new("RGB", (64, 64)))
                if not is_in_game:
                    self._owners.close(self)
                elif is_pressed:
                    self._owners.toggle(self, CARD)
                is_asked = self._owners.is_open(self)
                if window and not is_asked:
                    window.close()
                    window = shown = None
                elif is_asked and (window is None or time.monotonic() >= next_look):
                    area = overlay.window_rect(overlay.find_game())
                    picture = self.picture_of_item(overlay, area, is_first=window is None)
                    if window is None:
                        key.was_pressed()  # an impatient second press must not close the card at once
                    if picture is not None and picture is not shown and self._owners.is_open(self) and overlay.is_game_in_front():
                        window = window or overlay.OverlayWindow()
                        image = Image.open(io.BytesIO(picture))
                        window.show(image, *place_on_screen(CARD, area, image.size))
                        shown = picture
                    next_look = time.monotonic() + FOLLOW_SECONDS
                    self.error = ""
            except Exception as error:  # the next look must get a new chance
                traceback.print_exc()
                self.error = f"The item card could not be shown. ({error})"
                next_look = time.monotonic() + READ_TIMEOUT_SECONDS
                if window is None:
                    self._owners.close(self)
            overlay.wait_for_key(LOOK_SECONDS if is_in_game else LOOK_SECONDS_OUTSIDE_GAME)
        if window:
            window.close()
        key.listen(False)
        self._reader.close()

    def picture_of_item(self, overlay: Any, area: tuple[int, int, int, int], *, is_first: bool) -> bytes | None:
        """The card to show now. None when no item is found and a card is already open."""
        left, top, _right, bottom = area
        screen = overlay.take_picture(area)
        shrink = min(1, READ_HEIGHT / (bottom - top))
        lines = self._reader.read(screen.resize((round(screen.width * shrink), round(screen.height * shrink))))
        cards = self._read_cards()
        pointer_left, pointer_top = overlay.pointer_place()
        card = find_item(lines, cards, (round((pointer_left - left) * shrink), round((pointer_top - top) * shrink)))
        if card is None and not is_first:
            return None
        look, card = ("found", card) if card else ("last", last_pickup(cards))
        return self._draw(overlay, card, look, overlay.card_scale(area), self._read_answers(), self._work_dir)

    @staticmethod
    def _content(card: dict[str, Any] | None, look: str, scale: float, answers: dict[str, Any]) -> str:
        """Everything that can change the card. Without a change the old picture is still right."""
        return json.dumps([look, scale, card, answers.get(card["key"]) if card else None])

    def _draw(self, overlay: Any, card: dict[str, Any] | None, look: str, scale: float, answers: dict[str, Any], work_dir: Path) -> bytes:
        content = self._content(card, look, scale, answers)
        picture = self._pictures.get(content)
        if picture is None:
            query = urlencode({"card": card["key"] if card else "", "look": look, "height": CARD.height})
            picture = self._pictures[content] = _as_png(overlay.draw_card(f"{self._address}/overlay?{query}", work_dir, scale))
        return picture


def _as_png(image: Image.Image) -> bytes:
    content = io.BytesIO()
    image.save(content, "PNG", compress_level=1)  # 160 cards would take 300 MB without this
    return content.getvalue()
