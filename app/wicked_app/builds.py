from __future__ import annotations

import json
import sqlite3
from collections import Counter
from itertools import chain
from typing import Any, Collection, Iterable

from .database import _clean_modifier_display_name, known_value
from .donors import EMBER, choose_donors, donor_note, find_donors, has_rarity, is_for_now, target_rarity, transfer_problem
from .class_weapons import ClassWeapons, trait_weapons
from .equipment import HAVE, LATER, NOW, level_note, tier, wear_tier
from .item_sources import ItemSources
from .merchants import readable_name
from .next_steps import next_steps
from .player_items import LEGENDARY_GEM_SLOTS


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
GEM_COST_NOTE = "It costs 50 copper."
TRAIT_NAMES = "trait-names"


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


def name_parts(builds: list[dict[str, Any]], labels: dict[str, Any], classes: list[dict[str, Any]]) -> None:
    """A saved build keeps the name that an enchantment or a trait had then. Show the name of today."""
    for effect in (effect for build in builds for piece in build["pieces"] for effect in piece["effects"]):
        effect["label"] = labels.get(effect["key"], effect["label"])
    names = {trait["id"]: trait["name"] for source in classes for trait in source["traits"]}
    for trait in (trait for build in builds for trait in build["traits"]):
        trait["name"] = names.get(trait["id"], trait["name"])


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


def trait_name(asset_name: str, names: dict[str, str]) -> str:
    return names.get(asset_name) or readable_name(asset_name.rpartition("Trait")[2])


def part_facts(connection: sqlite3.Connection) -> dict[str, dict[str, str | None]]:
    """The picture of each item, gem and rune, and what a gem does."""
    rows = connection.execute("select catalogue_id, image_path, modifier_data from catalogue_items where record_type in ('item', 'rune')")
    return {
        row["catalogue_id"]: {"image": row["image_path"], "does": _clean_modifier_display_name(json.loads(row["modifier_data"]).get("effectText"), "")}
        for row in rows
    }


def class_progress(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rune_names = {
        identifier.removeprefix("assetGuid:"): row["display_name"]
        for row in connection.execute("select display_name, raw_identifiers from catalogue_items where record_type = 'rune'")
        for identifier in json.loads(row["raw_identifiers"])
    }
    trait_names = known_value(connection, TRAIT_NAMES) or {}
    progress = {row["number"]: row for row in connection.execute("select * from class_progress")}

    def unlocks(entries: str, unlocked: set[str]) -> list[dict[str, Any]]:
        return [
            {
                "id": str(guid),
                "name": rune_names.get(str(guid)) or trait_name(name, trait_names),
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
                    "number": row["number"],
                    "name": readable_name(row["name"].removesuffix("Class")),
                    "points": saved["points"] if saved else 0,
                    "earned": saved["earned"] if saved else 0,
                    "traits": traits,
                    "runes": runes,
                }
            )
    return classes


def build_advice(
    build: dict[str, Any],
    cards: list[dict[str, Any]],
    classes: list[dict[str, Any]],
    protected: dict[str, str] | None = None,
    sources: ItemSources | None = None,
    facts: dict[str, dict[str, str | None]] | None = None,
    weapons: dict[int, list[dict[str, str | None]]] | None = None,
) -> dict[str, Any]:
    """Match one build with the player's items: what each piece still needs, and what to do with each card.

    Protected are the cards that another build would wear, with the name of that build.
    """
    protected = protected or {}
    sources = sources or ItemSources()
    pieces, bases, better = _outfit(build, cards)
    wearable = _ids(bases, better)
    donors = choose_donors(pieces, bases, cards, wearable | protected.keys())
    embers = sum(card["quantity"] for card in cards if card["name"] == EMBER and tier(card) == HAVE)
    verdicts: dict[str, dict[str, Any]] = {}
    kept_notes: dict[str, dict[str, Any]] = {}
    class_weapons = ClassWeapons(weapons or {}, cards, sources)
    supplies = _Supplies(cards, classes, sources, class_weapons)
    shown = []

    def advise(card: dict[str, Any], kind: str, word: str, detail: str, note: str = "", parts: Iterable[tuple[str, str]] = ()) -> None:
        if kind == "wear":
            note = level_note(card)
            word = "Keep" if note else word
        answer = {"kind": kind, "word": word if tier(card) == HAVE else _get_word(card), "detail": detail, "note": note, "parts": []}
        verdicts.setdefault(card["id"], answer)["parts"] += [{"kind": kind, "type": part_type, "name": name} for part_type, name in parts]

    def keep(card: dict[str, Any]) -> None:
        note = f"Do not take this item apart. Your build {protected[card['id']]} can use it."
        kept_notes[card["id"]] = {"kind": None, "word": "", "detail": "", "note": note, "parts": []}

    for piece, base in zip(pieces, bases):
        if base:
            word = "Wear" if _is_owned(piece, base) and base["place"] != "equipped" else "Keep"
            advise(base, "wear", word, f"For your build: {SLOT_NAMES[piece['slot']].lower()}", parts=_wanted_parts(piece, base))
    for index, (piece, base, better_items) in enumerate(zip(pieces, bases, better)):
        slot_name = SLOT_NAMES[piece["slot"]]
        is_owned = _is_owned(piece, base)
        fixed = _fixed_parts(piece, base)
        gems, no_slot, make_room = _gems_that_fit(piece, base)
        effects = []
        for effect in piece["effects"]:
            if effect["label"] in fixed["effects"]:
                continue
            donor = donors.get((index, effect["key"]))
            candidates = [card for card, _effect in find_donors(piece, base, effect["key"], cards, ())]
            need = _effect_need(piece, base, effect, donor, candidates, wearable, protected)
            effects.append(need)
            if donor:
                need["isNow"] = is_for_now(donor, embers)
                advise(donor, "donor", "Donor", f"Donor for your {slot_name.lower()}: {effect['label']}", donor_note(donor, embers), [("effect", effect["key"])])
            if need["transfer"] or (need["status"] == "missing" and transfer_problem(piece, base) == ""):
                for card in candidates:
                    if card["id"] in protected:
                        keep(card)
        interim = []
        for card in better_items if is_owned else _each_better_than_the_last(piece, better_items):
            count = f"has {len(_matches(piece, card))} of {len(piece['effects'])}"
            if is_owned:
                advise(card, "wear", "", f"Better {slot_name.lower()}: {count}", parts=_wanted_parts(piece, card))
                continue
            goal = f"you have {_goal(piece, base)}: {count}"
            advise(card, "wear", "Wear", f"Until {goal}" if wear_tier(card) == HAVE else f"Wear it until {goal}", parts=_wanted_parts(piece, card))
            interim.append({"status": TIER_STATUS[wear_tier(card)], "cardId": card["id"], "note": f"Wear it until {goal}"})
        runes = [supplies.rune(rune, base) for rune in piece["runes"] if rune["name"] not in fixed["runes"]]
        for need in runes:
            if card := need.pop("card", None):
                advise(card, "part", "Keep", f"For your {slot_name.lower()}")
        shown.append(
            {
                "name": piece.get("name") or f"Any {slot_name.lower()}",
                "slot": slot_name,
                "rarity": piece["rarity"],
                **_facts_of(piece.get("catalogueId"), facts),
                "base": _base_need(piece, base, sources),
                "effects": effects,
                "effectsNote": fixed["effectsNote"],
                "gems": [supplies.gem_in_item(gem, base) or gem for gem in gems],
                "gemSlots": _gem_slots(piece, base),
                "gemsNote": no_slot,
                "makeRoom": make_room,
                "runes": [{**rune, **_facts_of(rune["id"], facts)} for rune in runes],
                "runesNote": fixed["runesNote"],
                "better": [card["id"] for card in better_items[:3]] if is_owned else [],
                "wear": interim,
            }
        )
    # A gem can come out of an item that nothing else above needs, so the gems choose last.
    wanted = wearable | protected.keys() | verdicts.keys()
    for piece, needs in zip(pieces, shown):
        slot_name = SLOT_NAMES[piece["slot"]].lower()
        for position, gem in enumerate(needs["gems"]):
            if "status" in gem:
                continue
            need = needs["gems"][position] = supplies.gem(gem, wanted)
            if loose := need.pop("loose", None):
                advise(loose, "part", "Keep", f"For your {slot_name}")
            if source := need.pop("source", None):
                advise(source, "gem", "Take the gem out", f"{gem['name']} for your {slot_name}", _gem_note(source), [("gem", gem["name"])])
            if need["status"] == "missing":
                for card in supplies.gem_sources(gem, wearable):
                    if card["id"] in protected:
                        need["note"] = _kept_for(card, protected[card["id"]])
                        keep(card)
        needs["gems"] = [{**gem, **_facts_of(gem["id"], facts)} for gem in needs["gems"]]
        parts = [needs["base"], *needs["effects"], *needs["gems"], *needs["runes"]]
        needs["done"], needs["total"] = sum(part["status"] == "done" for part in parts), len(parts)
    traits = [supplies.trait(trait) for trait in build.get("traits", [])]
    return {
        "steps": next_steps(pieces, shown, traits, cards, sources),
        "traitWeapons": trait_weapons(traits),
        "wearNow": [{**piece["wear"][0], "piece": piece["name"]} for piece in shown if piece["wear"] and piece["wear"][0]["status"] != "later"],
        "pieces": shown,
        "anyItem": [SLOT_NAMES[piece["slot"]].lower() for piece in build["pieces"] if piece not in pieces],
        "done": sum(piece["done"] for piece in shown),
        "total": sum(piece["total"] for piece in shown),
        "embers": {"need": len(donors), "held": embers},
        "cards": kept_notes | verdicts,
    }


def wearable_items(build: dict[str, Any], cards: list[dict[str, Any]]) -> set[str]:
    """The cards that the player would wear for this build, so none of them may be destroyed."""
    _pieces, bases, better = _outfit(build, cards)
    return _ids(bases, better)


def _outfit(
    build: dict[str, Any], cards: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any] | None], list[list[dict[str, Any]]]]:
    pieces = [piece for piece in build["pieces"] if _asks_for_something(piece)]
    bases = _choose_bases(pieces, cards)
    base_ids = {base["id"] for base in bases if base}
    return pieces, bases, [_better_items(piece, base, cards, base_ids) for piece, base in zip(pieces, bases)]


def _ids(bases: list[dict[str, Any] | None], better: list[list[dict[str, Any]]]) -> set[str]:
    return {card["id"] for card in (*filter(None, bases), *chain.from_iterable(better))}


def _asks_for_something(piece: dict[str, Any]) -> bool:
    """Any helmet of any rarity is no wish, so it is not progress either."""
    return bool(piece.get("catalogueId") or piece["rarity"] != "any" or piece["effects"] or piece["gems"] or piece["runes"])


def _facts_of(part_id: str | None, facts: dict[str, dict[str, str | None]] | None) -> dict[str, str | None]:
    return (facts or {}).get(part_id or "", {"image": None, "does": ""})


def _listed(names: list[str]) -> str:
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def _gem_slots(piece: dict[str, Any], base: dict[str, Any] | None) -> int | None:
    """None when nobody knows it yet: the item of the build is not in the save."""
    if base and has_rarity(piece, base):
        return max(base["gemSlots"], len(base["gems"]))
    return LEGENDARY_GEM_SLOTS if piece["rarity"] == "legendary" else None


def _gems_that_fit(piece: dict[str, Any], base: dict[str, Any] | None) -> tuple[list[dict[str, str]], str, str]:
    """The gems for the slots of the item, what has no slot, and which gem has to make room."""
    others_in_item = Counter(base["gems"]) if base else Counter()
    in_item, to_add = [], []
    for gem in piece["gems"]:
        is_in_item = others_in_item[gem["name"]] > 0
        others_in_item[gem["name"]] -= is_in_item
        (in_item if is_in_item else to_add).append(gem)
    wanted = in_item + to_add
    slots = _gem_slots(piece, base)
    if slots is None:
        return wanted, "", ""
    fitting, left = wanted[:slots], [gem["name"] for gem in wanted[slots:]]
    no_slot = f"No slot {'left ' if slots else ''}for {_listed(left)}." if left else ""
    too_many = len(fitting) - len(in_item) - (slots - len(base["gems"])) if _is_owned(piece, base) else 0
    return fitting, no_slot, _make_room(base, list(others_in_item.elements())[:too_many]) if too_many > 0 else ""


def _make_room(base: dict[str, Any], names: list[str]) -> str:
    now = f"{_listed(names)} {'is in the slot' if len(names) == 1 else 'are in the slots'} now."
    if base["rarity"] == "common":
        return f"{now} Eleanor can take {'it' if len(names) == 1 else 'them'} out, and you keep both."
    return f"{now} At Eleanor choose Destroy, never Extract. Extract destroys the item."


def _fixed_parts(piece: dict[str, Any], base: dict[str, Any] | None) -> dict[str, Any]:
    """A legendary has its own enchantments and runes. What else the build names for it cannot be done, so it is no need."""
    effects, runes = [effect["label"] for effect in piece["effects"]], [rune["name"] for rune in piece["runes"]]
    if target_rarity(piece, base) != "legendary":
        return {"effects": [], "effectsNote": "", "runes": [], "runesNote": ""}
    if base is None or not has_rarity(piece, base):
        note = "They come with the item, so there is nothing to add."
        return {"effects": effects, "effectsNote": note if effects else "", "runes": runes, "runesNote": note if runes else ""}
    effects = [effect["label"] for effect in piece["effects"] if all(effect["key"] != found["key"] for found in base["effects"])]
    runes = [name for name in runes if name not in base["runes"]]
    has = f"It has {_listed(base['runes'])}. " if base["runes"] else ""
    return {
        "effects": effects,
        "effectsNote": f"A legendary keeps its own enchantments, so it cannot get {_listed(effects)}." if effects else "",
        "runes": runes,
        "runesNote": f"{has}A legendary keeps its own runes, so it cannot get {_listed(runes)}." if runes else "",
    }


class _Supplies:
    """Gems and runes that the player has or can get. A loose gem, and an item with a gem, can fill one need only."""

    def __init__(self, cards: list[dict[str, Any]], classes: list[dict[str, Any]], sources: ItemSources, weapons: ClassWeapons) -> None:
        self.cards = sorted(cards, key=tier)
        self.used: Counter[str] = Counter()
        self.classes = classes
        self.sources = sources
        self.weapons = weapons

    def gem_in_item(self, gem: dict[str, str], base: dict[str, Any] | None) -> dict[str, Any] | None:
        if base is None or base["gems"].count(gem["name"]) <= self.used[f"{base['id']}:{gem['name']}"]:
            return None
        self.used[f"{base['id']}:{gem['name']}"] += 1
        return {**gem, "status": _status_on(base), "note": ""}

    def gem(self, gem: dict[str, str], wanted: Collection[str]) -> dict[str, Any]:
        loose = next((card for card in self.cards if card["catalogueId"] == gem["id"] and self.used[card["id"]] < card["quantity"]), None)
        source = next(iter(self.gem_sources(gem, wanted)), None)
        # A loose gem is the easiest, but one that comes later waits behind an item that the player can open now.
        if loose and (tier(loose) != LATER or source is None):
            self.used[loose["id"]] += 1
            return {**gem, "status": TIER_STATUS[tier(loose)], "cardId": loose["id"], "loose": loose, "note": ""}
        if source:
            self.used[source["id"]] += 1
            note = f"In {source['name']}. {_gem_note(source)}"
            return {**gem, "status": TIER_STATUS[tier(source)], "cardId": source["id"], "source": source, "note": note}
        return {**gem, "status": "missing", "note": self.sources.line(gem["id"])}

    def gem_sources(self, gem: dict[str, str], wanted: Collection[str]) -> list[dict[str, Any]]:
        """A common item survives, so it comes first. Another item is destroyed, so it must be one that nothing wants."""
        found = [
            card
            for card in self.cards
            if card["gems"].count(gem["name"]) > self.used[f"{card['id']}:{gem['name']}"]
            and self.used[card["id"]] == 0
            and tier(card) != LATER
            and card["rarity"] != "legendary"
            and (card["rarity"] == "common" or (card["place"] != "equipped" and card["id"] not in wanted))
        ]
        return sorted(found, key=lambda card: card["rarity"] != "common")

    def rune(self, rune: dict[str, str], base: dict[str, Any] | None) -> dict[str, Any]:
        if base and rune["name"] in base["runes"]:
            return {**rune, "status": _status_on(base), "note": ""}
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
                **self._unlock_of(source, unlock, "rune"),
            }
        card = next((card for card in self.cards if rune["name"] in (card["name"], *card["runes"])), None)
        if card is None:
            return {**rune, "status": "missing", "note": self.sources.line(rune["id"])}
        return {**rune, "status": TIER_STATUS[tier(card)], "cardId": card["id"], "card": card, "note": f"On {card['name']}"}

    def trait(self, trait: dict[str, str]) -> dict[str, Any]:
        for source in self.classes:
            for unlock in source["traits"]:
                if unlock["id"] == trait["id"] and not unlock["unlocked"]:
                    return {**trait, **self._unlock_of(source, unlock, "trait")}
        return trait

    def _unlock_of(self, source: dict[str, Any], unlock: dict[str, Any], kind: str) -> dict[str, Any]:
        weapon = self.weapons.best(source["number"])
        return {
            "unlock": {"class": source["name"], "cost": unlock["cost"], "points": source["points"], "weapon": weapon},
            "note": f"{source['name']} class {kind}, {unlock['cost']} points. You have {source['points']}.",
        }


def _status_on(base: dict[str, Any]) -> str:
    """Something that is already on the item of the build. It is progress only when the player owns that item."""
    return "done" if tier(base) == HAVE else "comes"


def _gem_note(card: dict[str, Any]) -> str:
    action = "Take the gem out at Eleanor. You keep both." if card["rarity"] == "common" else "Taking the gem out destroys this item."
    return f"{action} {GEM_COST_NOTE}"


def _kept_for(card: dict[str, Any], build_name: str) -> str:
    return f"{card['name']} has it, but your build {build_name} can use that item."


def _get_word(card: dict[str, Any]) -> str:
    if card["place"] == "trade":
        return "Trade" if card.get("affordable") else "Save up"
    return {"shop": "Buy", "sold": "Buy back", "reward": "Earn"}.get(card["place"], "Wait")


def _matches(piece: dict[str, Any], card: dict[str, Any]) -> list[dict[str, Any]]:
    wanted = {effect["key"] for effect in piece["effects"]}
    return [effect for effect in card["effects"] if effect["key"] in wanted]


def _wanted_parts(piece: dict[str, Any], card: dict[str, Any]) -> list[tuple[str, str]]:
    """The enchantments and gems of the piece that are on this item."""
    gems = [gem["name"] for gem in piece["gems"] if gem["name"] in card["gems"]]
    return [*(("effect", effect["key"]) for effect in _matches(piece, card)), *(("gem", name) for name in gems)]


def _is_copy(piece: dict[str, Any], card: dict[str, Any]) -> bool:
    if piece.get("catalogueId"):
        return card["catalogueId"] == piece["catalogueId"]
    is_useful = tier(card) == HAVE or bool(_matches(piece, card))
    return card["slot"] == piece["slot"] and has_rarity(piece, card) and is_useful


def _copy_rank(piece: dict[str, Any], card: dict[str, Any]) -> tuple[Any, ...]:
    matches = _matches(piece, card)
    rolls = sum(effect["score"] or 0 for effect in matches)
    return not has_rarity(piece, card), -len(matches), card["place"] != "equipped", -rolls, -(card["level"] or 0)


def _base_tier(piece: dict[str, Any], card: dict[str, Any]) -> float:
    # An owned copy of the wrong rarity is worse than the right one for sale, and better than one that comes later.
    is_wrong_rarity = tier(card) == HAVE and not has_rarity(piece, card)
    return (NOW + LATER) / 2 if is_wrong_rarity else tier(card)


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


def _is_owned(piece: dict[str, Any], base: dict[str, Any] | None) -> bool:
    return base is not None and tier(base) == HAVE and has_rarity(piece, base)


def _better_items(
    piece: dict[str, Any], base: dict[str, Any] | None, cards: list[dict[str, Any]], base_ids: set[str]
) -> list[dict[str, Any]]:
    """Items with more of the wanted enchantments than the player has now: better copies, or items to wear until the right one is there."""
    if _is_owned(piece, base):
        owned = len(_matches(piece, base))
        copies = [
            card
            for card in cards
            if tier(card) == NOW and _is_copy(piece, card) and has_rarity(piece, card) and card["id"] not in base_ids and len(_matches(piece, card)) > owned
        ]
        return sorted(copies, key=lambda card: _copy_rank(piece, card))
    others = base_ids - {base["id"]} if base else base_ids
    worn = [card for card in cards if card["place"] == "equipped" and card["slot"] == piece["slot"] and card["id"] not in others]
    most = min((len(_matches(piece, card)) for card in worn), default=0)
    if base and tier(base) == HAVE:
        most = max(most, len(_matches(piece, base)))
    better = [
        card
        for card in cards
        if card["slot"] == piece["slot"] and card["place"] != "equipped" and card["id"] not in base_ids and len(_matches(piece, card)) > most
    ]
    return sorted(better, key=lambda card: (wear_tier(card), -len(_matches(piece, card)), _copy_rank(piece, card)))


def _each_better_than_the_last(piece: dict[str, Any], better: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The best item that the player has, and what is worth buying or waiting for after that."""
    found: list[dict[str, Any]] = []
    for card in better:
        if not found or len(_matches(piece, card)) > len(_matches(piece, found[-1])):
            found.append(card)
    return found


def _goal(piece: dict[str, Any], base: dict[str, Any] | None) -> str:
    is_wrong_rarity = base is not None and not has_rarity(piece, base)
    return piece["name"] if piece.get("name") and not is_wrong_rarity else f"a {piece['rarity']} one"


def _rarity_problem(piece: dict[str, Any], base: dict[str, Any]) -> str:
    return "" if has_rarity(piece, base) else f"This one is {base['rarity']}. The build needs a {piece['rarity']} one."


def _base_need(piece: dict[str, Any], base: dict[str, Any] | None, sources: ItemSources) -> dict[str, Any]:
    source = sources.line(piece["catalogueId"], piece["rarity"]) if piece.get("catalogueId") else "No shop or reward in your save has one."
    if base is None:
        return {"status": "missing", "cardId": None, "note": source}
    if tier(base) != HAVE:
        return {"status": TIER_STATUS[tier(base)], "cardId": base["id"], "note": _rarity_problem(piece, base)}
    if problem := _rarity_problem(piece, base):
        return {"status": "have", "cardId": base["id"], "note": f"{problem} {source}"}
    return {"status": "done", "cardId": base["id"], "note": ""}


def _effect_need(
    piece: dict[str, Any],
    base: dict[str, Any] | None,
    effect: dict[str, Any],
    donor: dict[str, Any] | None,
    candidates: list[dict[str, Any]],
    wearable: set[str],
    protected: dict[str, str],
) -> dict[str, Any]:
    need = {"key": effect["key"], "label": effect["label"], "cardId": None, "others": [], "transfer": False, "note": ""}
    if base and any(found["key"] == effect["key"] for found in base["effects"]):
        return {**need, "status": _status_on(base)}
    if problem := transfer_problem(piece, base):
        return {**need, "status": "missing", "note": problem}
    others = [card["id"] for card in candidates if card is not donor and card["id"] not in wearable and card["id"] not in protected][:4]
    if donor:
        return {**need, "status": TIER_STATUS[tier(donor)], "cardId": donor["id"], "others": others, "transfer": True}
    if others:
        note = "The donors are used for another enchantment, or your copy already has one from the same group."
    elif worn_first := next((card for card in candidates if card["id"] in wearable), None):
        note = f"{worn_first['name']} has it, but that is an item to wear."
    elif kept := next((card for card in candidates if card["id"] in protected), None):
        note = _kept_for(kept, protected[kept["id"]])
    else:
        note = "No donor in your items or in the shops."
    return {**need, "status": "missing", "others": others, "note": note}
