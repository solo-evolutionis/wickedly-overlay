from __future__ import annotations

import json
import sqlite3
from typing import Any

from .equipment import HAVE, LATER, level_note, tier, wear_tier
from .item_sources import KINDS, TRADE, ItemSources, can_pay
from .next_steps import PLACES, card_steps


RARITIES = ("common", "magical", "plagued", "legendary")


def weapons_by_class(connection: sqlite3.Connection) -> dict[int, list[dict[str, str | None]]]:
    found: dict[int, list[dict[str, str | None]]] = {}
    for row in connection.execute("select catalogue_id, display_name, image_path, modifier_data from catalogue_items where record_type = 'item'"):
        if number := json.loads(row["modifier_data"]).get("characterClass"):
            found.setdefault(number, []).append({"id": row["catalogue_id"], "name": row["display_name"], "image": row["image_path"]})
    return found


class ClassWeapons:
    """The weapon in the hand decides which class gets the points. This finds the easiest weapon of a class, not the strongest."""

    def __init__(self, weapons: dict[int, list[dict[str, str | None]]], cards: list[dict[str, Any]], sources: ItemSources) -> None:
        self._weapons = weapons
        self._cards = cards
        self._sources = sources

    def best(self, number: int) -> dict[str, Any] | None:
        weapons = self._weapons.get(number, [])
        ids = {weapon["id"] for weapon in weapons}
        cards = [card for card in self._cards if card["catalogueId"] in ids and _where(card)]
        if cards:
            card = min(cards, key=_rank)
            return {"cardId": card["id"], "name": card["name"], "image": card["image"], "where": " ".join(filter(None, (_where(card), level_note(card))))}
        known = [(source, weapon) for weapon in weapons if (source := self._sources.best(weapon["id"]))]
        if known:
            _source, weapon = min(known, key=lambda entry: (*self._source_rank(entry[0]), entry[1]["name"]))
            return {"cardId": None, "name": weapon["name"], "image": weapon["image"], "where": self._sources.line(weapon["id"])}
        return None

    def _source_rank(self, source: dict[str, Any]) -> tuple[Any, ...]:
        is_unpaid = source["kind"] == TRADE and not can_pay(source["price"])
        levels_to_go = max(0, (source["level"] or 0) - self._sources.shop_levels.get(source["place"], 0))
        return is_unpaid, KINDS.index(source["kind"]), levels_to_go


def trait_weapons(traits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per class: the locked traits of the build, the points for all of them together, and the weapon to use."""
    found: dict[str, dict[str, Any]] = {}
    for trait in traits:
        if unlock := trait.get("unlock"):
            entry = found.setdefault(unlock["class"], {"class": unlock["class"], "traits": [], "points": unlock["points"], "cost": 0, "weapon": unlock["weapon"]})
            entry["traits"].append(trait["name"])
            entry["cost"] += unlock["cost"]
    return [entry for entry in found.values() if entry["points"] < entry["cost"]]


def _where(card: dict[str, Any]) -> str:
    if card["place"] == "equipped":
        return "You wear it now. Keep using it."
    if tier(card) == HAVE:
        return PLACES[card["place"]]
    return next((step.where for step in card_steps(card)), "")


def _rank(card: dict[str, Any]) -> tuple[Any, ...]:
    levels_to_go = (card.get("stockLevel") or 0) - (card.get("shopLevel") or 0) if tier(card) == LATER else 0
    return card["place"] != "equipped", wear_tier(card), levels_to_go, bool(level_note(card)), -(card["level"] or 0), -RARITIES.index(card["rarity"])
