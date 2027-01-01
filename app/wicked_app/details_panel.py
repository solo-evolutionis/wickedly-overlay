from __future__ import annotations

import re
from difflib import SequenceMatcher, get_close_matches
from typing import Any, Iterable, NamedTuple

from .item_card import SAME_NAME, Line, plain_text


# In pixels of a picture of 2000 x 1125, from the left top of the panel.
NAME_MIDDLE = (15, 51)
NAME_MARGIN = (8, 8)  # a panel that moves, or another panel, has its name somewhere else
LINE_STEP = 24
LONGEST_EFFECT = 4  # lines
SAME_WORD = 0.75  # the text reader can miss a letter, but "fire" and "ice" are not the same


class PanelMark(NamedTuple):
    """The mark at one enchantment or gem. The top is that of its first line, from the top of the panel."""

    kind: str
    top: float
    lines: int


def panel_marks(lines: Iterable[Line], cards: Iterable[dict[str, Any]], answers: dict[str, dict[str, Any]]) -> list[PanelMark]:
    """The wanted enchantments and gems of the item in the panel. Nothing when the text does not say for sure which item it is."""
    lines = sorted(lines, key=lambda line: line[2])
    found = {
        tuple(PanelMark(part["kind"], *places[part["type"], part["name"]]) for part in _parts(card, answers))
        for card in _cards_with_this_name(lines, cards)
        if (places := _places_of_everything(lines, card)) is not None
    }
    return sorted(set(found.pop()), key=lambda mark: mark.top) if len(found) == 1 else []


def _parts(card: dict[str, Any], answers: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    return [] if card["place"] == "equipped" else answers[card["key"]]["parts"]


def _cards_with_this_name(lines: list[Line], cards: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    names = [
        plain_text(text)
        for text, left, top, height in lines
        if abs(left - NAME_MIDDLE[0]) <= NAME_MARGIN[0] and abs(top + height / 2 - NAME_MIDDLE[1]) <= NAME_MARGIN[1]
    ]
    by_name: dict[str, list[dict[str, Any]]] = {}
    for card in cards:
        by_name.setdefault(plain_text(card["name"]), []).append(card)
    same = get_close_matches(names[0], by_name, 1, SAME_NAME) if len(names) == 1 else []
    return by_name[same[0]] if same else []


def _places_of_everything(lines: list[Line], card: dict[str, Any]) -> dict[tuple[str, str], tuple[float, int]] | None:
    """Where each enchantment and gem of the card is. None when the panel shows more, less or something else."""
    texts = [("effect", effect["key"], effect["text"] if effect["readable"] else None) for effect in card["effects"]]
    texts += [("gem", name, text) for name, text in zip(card["gems"], card["gemEffects"])]
    if not _has_count(lines, "enchantments", len(card["effects"])) or not _has_count(lines, "gems", len(card["gems"])):
        return None
    places = {}
    for part_type, name, text in texts:
        found = _places_of(lines, text) if text else []
        if len(found) != 1:
            return None
        places[part_type, name] = found[0]
    return places


def _has_count(lines: list[Line], title: str, count: int) -> bool:
    """The panel says "Enchantments 2/3". Without this title, or when it is not clear, only the lines decide."""
    shown = [found[1] for text, *_place in lines if (found := re.match(rf"{title}\W+(\d+)\s*/", text.casefold()))]
    return shown in ([], [str(count)])


def _places_of(lines: list[Line], text: str) -> list[tuple[float, int]]:
    """The top and the number of lines of this text. A long text goes on in the next line."""
    wanted = _words(text)
    found = []
    for first in range(len(lines)):
        seen = ""
        for last in range(first, min(first + LONGEST_EFFECT, len(lines))):
            if last > first and not 0 < _middle(lines[last]) - _middle(lines[last - 1]) < LINE_STEP * 1.25:
                break
            seen += " " + lines[last][0]
            if _are_same_words(wanted, _words(seen)) and _has_numbers(text, seen):
                found.append((_middle(lines[first]) - LINE_STEP / 2, last - first + 1))
    return found


def _middle(line: Line) -> float:
    return line[2] + line[3] / 2


def _words(text: str) -> list[str]:
    return [word for word in plain_text(text).split() if word != "x" and re.search(r"\d", word) is None]


def _has_numbers(text: str, seen: str) -> bool:
    """The app writes X for a number that it does not know."""
    numbers = re.findall(r"\d+|\bx\b", plain_text(text))
    found = re.findall(r"\d+", plain_text(seen))
    return len(numbers) == len(found) and all(number in ("x", other) for number, other in zip(numbers, found))


def _are_same_words(wanted: list[str], seen: list[str]) -> bool:
    return len(wanted) == len(seen) and all(SequenceMatcher(None, *pair).ratio() >= SAME_WORD for pair in zip(wanted, seen))
