from __future__ import annotations

from typing import Any, Collection

from .equipment import HAVE, LATER, fits_slot, tier


RING_NOTE = "Rings cannot be changed. Find one that already has this."
LEGENDARY_NOTE = "A legendary comes with its own enchantments. You cannot add others."
EMBER = "Essence Ember"
EMBER_NOTE = f"Needs an {EMBER}."
DESTROYED_NOTE = "Moving the enchantment destroys this item."
PLAGUED_KINDS = {1, 2}  # the plagued enchantment or class trait, and the drawback


def movable_effects(card: dict[str, Any]) -> list[dict[str, Any]]:
    """The enchantments that an Essence Ember can take from this item. A legendary, a ring or a worn item gives none."""
    if card["slot"] in (None, "ring") or card["place"] == "equipped" or card["rarity"] == "legendary":
        return []
    return [effect for effect in card["effects"] if effect["readable"] and not effect["bad"] and effect["kind"] not in PLAGUED_KINDS]


def donors_by_effect(cards: list[dict[str, Any]], kept: Collection[str]) -> dict[str, list[str]]:
    """For the donor finder: the keys of the items that can give each enchantment."""
    found: dict[str, list[str]] = {}
    for card in cards:
        if card["id"] not in kept:
            for key in {effect["key"] for effect in movable_effects(card)}:
                found.setdefault(key, []).append(card["key"])
    return found


def find_donors(
    piece: dict[str, Any], base: dict[str, Any] | None, key: str, cards: list[dict[str, Any]], kept: Collection[str]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    rarity = _target_rarity(piece, base)
    found = [
        (card, effect)
        for card in cards
        if card["id"] not in kept and rarity in ("any", card["rarity"])
        for effect in movable_effects(card)
        if effect["key"] == key and fits_slot(effect["fits"], piece["slot"])
    ]
    return sorted(found, key=lambda entry: (tier(entry[0]), -(entry[1]["score"] or 0)))


def has_rarity(piece: dict[str, Any], card: dict[str, Any]) -> bool:
    return piece["rarity"] in ("any", card["rarity"])


def _target_rarity(piece: dict[str, Any], base: dict[str, Any] | None) -> str:
    return base["rarity"] if base and piece["rarity"] == "any" else piece["rarity"]


def transfer_problem(piece: dict[str, Any], base: dict[str, Any] | None) -> str:
    if piece["slot"] == "ring":
        return RING_NOTE
    if _target_rarity(piece, base) == "legendary":
        return LEGENDARY_NOTE
    if base is None:
        return ""
    if not has_rarity(piece, base):
        return "First get the right rarity."
    if base["exalted"]:
        return "Your copy is exalted, so its enchantments are locked."
    return ""


def choose_donors(
    pieces: list[dict[str, Any]], bases: list[dict[str, Any] | None], cards: list[dict[str, Any]], kept: Collection[str]
) -> dict[tuple[int, str], dict[str, Any]]:
    groups = [{effect["group"] for effect in base["effects"]} if base else set() for base in bases]
    wishes = []
    for index, (piece, base) in enumerate(zip(pieces, bases)):
        on_base = {effect["key"] for effect in base["effects"]} if base else set()
        for effect in piece["effects"]:
            if effect["key"] in on_base or transfer_problem(piece, base):
                continue
            wishes.append((index, effect["key"], find_donors(piece, base, effect["key"], cards, kept)))
    chosen: dict[tuple[int, str], dict[str, Any]] = {}
    used: set[str] = set()
    # One donor gives one enchantment. The enchantment with the fewest donors chooses first.
    for index, key, found in sorted(wishes, key=lambda wish: len(wish[2])):
        for card, effect in found:
            is_blocked = effect["group"] and effect["group"] in groups[index]  # an item can hold one enchantment per group
            if card["id"] not in used and not is_blocked:
                chosen[index, key] = card
                used.add(card["id"])
                groups[index].add(effect["group"])
                break
    return chosen


def is_for_now(donor: dict[str, Any], embers: int) -> bool:
    return embers > 0 and tier(donor) != LATER


def donor_note(donor: dict[str, Any], embers: int) -> str:
    if embers > 0:
        return DESTROYED_NOTE
    return f"{'Keep as donor. ' if tier(donor) == HAVE else ''}{EMBER_NOTE} {DESTROYED_NOTE}"
