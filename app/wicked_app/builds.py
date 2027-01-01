from __future__ import annotations

import json
import sqlite3
from collections import Counter
from typing import Any

from .equipment import fits_slot
from .merchants import readable_name


HAVE, NOW, LATER = 0, 1, 2
PLACE_TIERS = {"equipped": HAVE, "bag": HAVE, "stash": HAVE, "quest": HAVE, "shop": NOW, "sold": NOW}
TIER_STATUS = {HAVE: "have", NOW: "get", LATER: "later"}
SLOT_NAMES = {
    "weapon": "Weapon",
    "bow": "Bow",
    "body": "Body armour",
    "helmet": "Helmet",
    "trousers": "Trousers",
    "gloves": "Gloves",
    "ring": "Ring",
    "shield": "Shield",
    "offhand": "Off-hand",
}
RING_NOTE = "Rings cannot be changed. Find one that already has this."
LEGENDARY_NOTE = "A legendary comes with its own enchantments. You cannot add others."
EMBER = "Essence Ember"
EMBER_NOTE = f"Needs an {EMBER}."


def list_builds(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute("select id, name, pieces, traits, active from builds order by name collate nocase, id")
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "pieces": json.loads(row["pieces"]),
            "traits": json.loads(row["traits"]),
            "active": bool(row["active"]),
        }
        for row in rows
    ]


def name_effects(builds: list[dict[str, Any]], labels: dict[str, Any]) -> None:
    """A saved build keeps the name that an enchantment had then. Show the name of today."""
    for effect in (effect for build in builds for piece in build["pieces"] for effect in piece["effects"]):
        effect["label"] = labels.get(effect["key"], effect["label"])


def save_build(
    connection: sqlite3.Connection, name: str, pieces: list[dict[str, Any]], traits: list[dict[str, Any]], build_id: int | None = None
) -> int:
    values = (name, json.dumps(pieces), json.dumps(traits))
    if build_id is None:
        build_id = connection.execute("insert into builds (name, pieces, traits) values (?, ?, ?)", values).lastrowid
        activate_build(connection, build_id)
    elif not connection.execute("update builds set name = ?, pieces = ?, traits = ? where id = ?", (*values, build_id)).rowcount:
        raise LookupError("That build does not exist any more.")
    connection.commit()
    return build_id


def activate_build(connection: sqlite3.Connection, build_id: int) -> None:
    connection.execute("update builds set active = (id = ?)", (build_id,))
    connection.commit()


def delete_build(connection: sqlite3.Connection, build_id: int) -> None:
    was_active = connection.execute("select active from builds where id = ?", (build_id,)).fetchone()
    connection.execute("delete from builds where id = ?", (build_id,))
    if was_active and was_active["active"]:
        connection.execute("update builds set active = 1 where id = (select max(id) from builds)")
    connection.commit()


def trait_name(asset_name: str) -> str:
    return readable_name(asset_name.rpartition("Trait")[2])


def class_progress(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rune_names = {
        identifier.removeprefix("assetGuid:"): row["display_name"]
        for row in connection.execute("select display_name, raw_identifiers from catalogue_items where record_type = 'rune'")
        for identifier in json.loads(row["raw_identifiers"])
    }
    progress = {row["number"]: row for row in connection.execute("select * from class_progress")}

    def unlocks(entries: str, unlocked: set[str]) -> list[dict[str, Any]]:
        return [
            {
                "id": str(guid),
                "name": rune_names.get(str(guid)) or trait_name(name),
                "cost": cost,
                "unlocked": str(guid) in unlocked,
            }
            for guid, cost, name in json.loads(entries)
        ]

    classes = []
    for row in connection.execute("select * from character_classes order by name"):
        saved = progress.get(row["number"])
        unlocked = set(json.loads(saved["unlocked"])) if saved else set()
        traits, runes = unlocks(row["traits"], unlocked), unlocks(row["runes"], unlocked)
        if traits:
            classes.append(
                {
                    "name": readable_name(row["name"].removesuffix("Class")),
                    "points": saved["points"] if saved else 0,
                    "earned": saved["earned"] if saved else 0,
                    "traits": traits,
                    "runes": runes,
                }
            )
    return classes


def build_advice(build: dict[str, Any], cards: list[dict[str, Any]], classes: list[dict[str, Any]]) -> dict[str, Any]:
    """Match one build with the player's items: what each piece still needs, and what to do with each card."""
    pieces = [piece for piece in build["pieces"] if _asks_for_something(piece)]
    bases = _choose_bases(pieces, cards)
    base_ids = {base["id"] for base in bases if base}
    donors = _choose_donors(pieces, bases, cards)
    embers = sum(card["quantity"] for card in cards if card["name"] == EMBER and _tier(card) == HAVE)
    verdicts: dict[str, dict[str, str]] = {}
    supplies = _Supplies(cards, classes)
    shown = []
    for index, (piece, base) in enumerate(zip(pieces, bases)):
        slot_name = SLOT_NAMES[piece["slot"]]
        effects = [_effect_need(piece, base, effect, cards, base_ids, donors.get((index, effect["key"]))) for effect in piece["effects"]]
        better = _better_copies(piece, base, cards, base_ids)
        needs = {
            "name": piece.get("name") or f"Any {slot_name.lower()}",
            "base": _base_need(piece, base),
            "effects": effects,
            "gems": [supplies.gem(gem, base) for gem in piece["gems"]],
            "runes": [supplies.rune(rune, base) for rune in piece["runes"]],
            "better": [card["id"] for card in better[:3]],
        }
        if base:
            word = "Keep" if _tier(base) == HAVE else _get_word(base)
            verdicts[base["id"]] = {"word": word, "detail": f"For your build: {slot_name.lower()}"}
        for effect in effects:
            if effect["status"] in TIER_STATUS.values() and effect["cardId"]:
                card = effect["card"]
                effect.update(_donor_move(card, embers))
                word = "Donor" if _tier(card) == HAVE else _get_word(card)
                verdicts.setdefault(card["id"], {"word": word, "detail": f"Donor for your {slot_name.lower()}: {effect['label']}"})
        for card in better:
            count = len(_matches(piece, card))
            verdicts.setdefault(card["id"], {"word": _get_word(card), "detail": f"Better {slot_name.lower()}: has {count} of {len(piece['effects'])}"})
        for need in (*needs["gems"], *needs["runes"]):
            if card := need.pop("card", None):
                verdicts.setdefault(card["id"], {"word": "Keep" if _tier(card) == HAVE else _get_word(card), "detail": f"For your {slot_name.lower()}"})
        for effect in effects:
            effect.pop("card", None)
        parts = [needs["base"], *effects, *needs["gems"], *needs["runes"]]
        needs["done"], needs["total"] = sum(part["status"] == "done" for part in parts), len(parts)
        shown.append(needs)
    transfers = sum(effect["transfer"] for piece in shown for effect in piece["effects"])
    return {
        "pieces": shown,
        "anyItem": [SLOT_NAMES[piece["slot"]].lower() for piece in build["pieces"] if piece not in pieces],
        "done": sum(piece["done"] for piece in shown),
        "total": sum(piece["total"] for piece in shown),
        "embers": {"need": transfers, "held": embers},
        "cards": verdicts,
    }


def _asks_for_something(piece: dict[str, Any]) -> bool:
    """Any helmet of any rarity is no wish, so it is not progress either."""
    return bool(piece.get("catalogueId") or piece["rarity"] != "any" or piece["effects"] or piece["gems"] or piece["runes"])


class _Supplies:
    """Gems and runes that the player has. A loose gem can fill one need only."""

    def __init__(self, cards: list[dict[str, Any]], classes: list[dict[str, Any]]) -> None:
        self.cards = sorted(cards, key=_tier)
        self.used: Counter[str] = Counter()
        self.classes = classes

    def gem(self, gem: dict[str, str], base: dict[str, Any] | None) -> dict[str, Any]:
        if base and base["gems"].count(gem["name"]) > self.used[f"{base['id']}:{gem['name']}"]:
            self.used[f"{base['id']}:{gem['name']}"] += 1
            return {**gem, "status": "done", "note": ""}
        for card in self.cards:
            if card["catalogueId"] == gem["id"] and self.used[card["id"]] < card["quantity"]:
                self.used[card["id"]] += 1
                return {**gem, "status": TIER_STATUS[_tier(card)], "cardId": card["id"], "card": card, "note": ""}
        return {**gem, "status": "missing", "note": "You do not have it"}

    def rune(self, rune: dict[str, str], base: dict[str, Any] | None) -> dict[str, Any]:
        if base and rune["name"] in base["runes"]:
            return {**rune, "status": "done", "note": ""}
        sources = [
            (unlock["unlocked"], source, unlock) for source in self.classes for unlock in source["runes"] if unlock["name"] == rune["name"]
        ]
        if sources:
            unlocked, source, unlock = max(sources, key=lambda entry: entry[0])
            if unlocked:
                return {**rune, "status": "have", "note": f"Unlocked as {source['name']}"}
            return {
                **rune,
                "status": "get" if source["points"] >= unlock["cost"] else "missing",
                "note": f"{source['name']} class, {unlock['cost']} points. You have {source['points']}",
            }
        card = next((card for card in self.cards if rune["name"] in (card["name"], *card["runes"])), None)
        if card is None:
            return {**rune, "status": "missing", "note": "You do not have it"}
        return {**rune, "status": TIER_STATUS[_tier(card)], "cardId": card["id"], "card": card, "note": f"On {card['name']}"}


def _tier(card: dict[str, Any]) -> int:
    if card["place"] == "trade":
        return NOW if card.get("affordable") else LATER
    return PLACE_TIERS.get(card["place"], LATER)


def _get_word(card: dict[str, Any]) -> str:
    if card["place"] == "trade":
        return "Trade" if card.get("affordable") else "Save up"
    return {"shop": "Buy", "sold": "Buy back", "reward": "Earn"}.get(card["place"], "Wait")


def _matches(piece: dict[str, Any], card: dict[str, Any]) -> list[dict[str, Any]]:
    wanted = {effect["key"] for effect in piece["effects"]}
    return [effect for effect in card["effects"] if effect["key"] in wanted]


def _has_rarity(piece: dict[str, Any], card: dict[str, Any]) -> bool:
    return piece["rarity"] in ("any", card["rarity"])


def _is_copy(piece: dict[str, Any], card: dict[str, Any]) -> bool:
    if piece.get("catalogueId"):
        return card["catalogueId"] == piece["catalogueId"]
    is_useful = _tier(card) == HAVE or bool(_matches(piece, card))
    return card["slot"] == piece["slot"] and _has_rarity(piece, card) and is_useful


def _copy_rank(piece: dict[str, Any], card: dict[str, Any]) -> tuple[Any, ...]:
    matches = _matches(piece, card)
    rolls = sum(effect["score"] or 0 for effect in matches)
    return not _has_rarity(piece, card), -len(matches), card["place"] != "equipped", -rolls, -(card["level"] or 0)


def _base_tier(piece: dict[str, Any], card: dict[str, Any]) -> float:
    # An owned copy of the wrong rarity is worse than the right one for sale, and better than one that comes later.
    is_wrong_rarity = _tier(card) == HAVE and not _has_rarity(piece, card)
    return (NOW + LATER) / 2 if is_wrong_rarity else _tier(card)


def _choose_bases(pieces: list[dict[str, Any]], cards: list[dict[str, Any]]) -> list[dict[str, Any] | None]:
    bases: list[dict[str, Any] | None] = [None] * len(pieces)
    used: set[str] = set()
    # A piece that names its item chooses first, so that an "any helmet" piece cannot take that copy.
    for index in sorted(range(len(pieces)), key=lambda index: not pieces[index].get("catalogueId")):
        piece = pieces[index]
        copies = [card for card in cards if card["id"] not in used and _is_copy(piece, card)]
        if copies:
            base = min(copies, key=lambda card: (_base_tier(piece, card), *_copy_rank(piece, card)))
            bases[index] = base
            used.add(base["id"])
    return bases


def _better_copies(
    piece: dict[str, Any], base: dict[str, Any] | None, cards: list[dict[str, Any]], base_ids: set[str]
) -> list[dict[str, Any]]:
    if base is None or _tier(base) != HAVE:
        return []
    copies = [
        card
        for card in cards
        if card["id"] not in base_ids
        and _tier(card) == NOW
        and _is_copy(piece, card)
        and _has_rarity(piece, card)
        and len(_matches(piece, card)) > len(_matches(piece, base))
    ]
    return sorted(copies, key=lambda card: _copy_rank(piece, card))


def _donor_cards(
    piece: dict[str, Any], key: str, cards: list[dict[str, Any]], base_ids: set[str]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    found = [
        (card, effect)
        for card in cards
        if card["slot"] not in (None, "ring")
        and card["id"] not in base_ids
        and card["place"] != "equipped"
        and _has_rarity(piece, card)
        for effect in card["effects"]
        if effect["key"] == key and fits_slot(effect["fits"], piece["slot"])
    ]
    return sorted(found, key=lambda entry: (_tier(entry[0]), -(entry[1]["score"] or 0)))


def _rarity_problem(piece: dict[str, Any], base: dict[str, Any]) -> str:
    return "" if _has_rarity(piece, base) else f"This one is {base['rarity']}. The build needs a {piece['rarity']} one."


def _transfer_problem(piece: dict[str, Any], base: dict[str, Any] | None) -> str:
    if piece["rarity"] == "legendary":
        return LEGENDARY_NOTE
    if base is None:
        return ""
    if _rarity_problem(piece, base):
        return "First get the right rarity."
    if base["exalted"]:
        return "Your copy is exalted, so its enchantments are locked."
    return ""


def _choose_donors(
    pieces: list[dict[str, Any]], bases: list[dict[str, Any] | None], cards: list[dict[str, Any]]
) -> dict[tuple[int, str], dict[str, Any]]:
    base_ids = {base["id"] for base in bases if base}
    groups = [{effect["group"] for effect in base["effects"]} if base else set() for base in bases]
    wishes = []
    for index, (piece, base) in enumerate(zip(pieces, bases)):
        on_base = {effect["key"] for effect in base["effects"]} if base else set()
        for effect in piece["effects"]:
            if piece["slot"] == "ring" or effect["key"] in on_base or _transfer_problem(piece, base):
                continue
            wishes.append((index, effect["key"], _donor_cards(piece, effect["key"], cards, base_ids)))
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


def _donor_move(donor: dict[str, Any], embers: int) -> dict[str, Any]:
    """If the player can use this donor now, and what it waits for. The list over the game shows this."""
    if embers > 0:
        return {"isNow": _tier(donor) != LATER, "wait": ""}
    return {"isNow": False, "wait": f"Keep as donor. {EMBER_NOTE}" if _tier(donor) == HAVE else EMBER_NOTE}


def _base_need(piece: dict[str, Any], base: dict[str, Any] | None) -> dict[str, Any]:
    if base is None:
        return {"status": "missing", "cardId": None, "note": "You do not have it, and no shop or reward in your save has it."}
    if _tier(base) != HAVE:
        return {"status": TIER_STATUS[_tier(base)], "cardId": base["id"], "note": _rarity_problem(piece, base)}
    if problem := _rarity_problem(piece, base):
        return {"status": "have", "cardId": base["id"], "note": problem}
    missing_slots = len(piece["gems"]) - base["gemSlots"]
    note = f"The build uses {len(piece['gems'])} gems, but this copy has {base['gemSlots']} gem slot{'' if base['gemSlots'] == 1 else 's'}." if missing_slots > 0 else ""
    return {"status": "done", "cardId": base["id"], "note": note}


def _effect_need(
    piece: dict[str, Any],
    base: dict[str, Any] | None,
    effect: dict[str, Any],
    cards: list[dict[str, Any]],
    base_ids: set[str],
    donor: dict[str, Any] | None,
) -> dict[str, Any]:
    need = {"key": effect["key"], "label": effect["label"], "cardId": None, "others": [], "transfer": False, "note": ""}
    if base and any(found["key"] == effect["key"] for found in base["effects"]):
        return {**need, "status": "done"}
    if piece["slot"] == "ring":
        return {**need, "status": "missing", "note": RING_NOTE}
    if problem := _transfer_problem(piece, base):
        return {**need, "status": "missing", "note": problem}
    others = [card["id"] for card, _effect in _donor_cards(piece, effect["key"], cards, base_ids) if card is not donor]
    if donor is None:
        note = (
            "The donors are used for another enchantment, or your copy already has one from the same group."
            if others
            else "No donor in your items or in the shops."
        )
        return {**need, "status": "missing", "others": others[:4], "note": note}
    return {**need, "status": TIER_STATUS[_tier(donor)], "cardId": donor["id"], "card": donor, "others": others[:4], "transfer": True}
