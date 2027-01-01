from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from .activities import known_activities, rewarding_activity
from .database import (
    EQUIPMENT_ITEM_CATEGORIES,
    _clean_modifier_display_name,
    _modifier_quality_score,
    known_value,
    list_owned_items,
    show_numbers_as_x,
)
from .equipment import slot_of
from .finley import FINLEY, FINLEY_PLACE
from .game_rules import REQUIRED_LEVEL, asset_guid, value_at_level
from .game_ui import face_file_name
from .item_history import OWNED_KINDS, first_seen_times, item_key
from .merchants import VENDOR_BUYBACK, VENDOR_STOCK, VENDOR_TRADE
from .owned_display import _build_modifier_display, _format_numeric
from .rolls import item_word, judge_score, judge_step
from .save_import import HERO_LEVEL


REWARD = "generated_activity_reward"
LEGENDARY_GEM_SLOTS = 1  # the game opens it, and the save does not say so
PLACEHOLDER = re.compile(r"\{\d+\}")
BONUS_NOTE = re.compile(r" (before the .+ bonus)$")
SLOT_ITEM_TYPES = {"BodyDataAsset": "Body armour", "PantsDataAsset": "Trousers", "GlovesDataAsset": "Gloves", "HelmDataAsset": "Helmet"}
CATEGORY_NAMES = {"quivers": "Bow", "rings": "Ring", "shields": "Shield", "other-items": "Item", "quick-items": "Quick item"}
WEAPON_NAMES = {"woodcuttersAxes": "Woodcutter's axe", "greatshields": "Great shield"}
SINGULAR_ENDINGS = (("staves", "staff"), ("ives", "ife"), ("s", ""))
KEEP_PLURAL = ("gauntlets", "daggers", "fists", "embers", "runes", "resources", "ingredients")


def player_items(connection: sqlite3.Connection) -> dict[str, object]:
    items = list_owned_items(connection)
    items = [item for item in items if item["source_kind"] != "unknown" and item.get("catalogue_display_name")]
    item_types = dict(
        connection.execute("select catalogue_id, item_type from catalogue_items where record_type in ('item', 'rune')")
    )
    limits, names, activities = _enchantment_limits(connection), _gem_and_rune_names(connection), known_activities(connection)
    gem_effects = _gem_effects(connection)
    held = Counter()
    copies = Counter()
    for item in items:
        if item["source_kind"] in OWNED_KINDS:
            held[item["raw_fields"].get("asset_guid")] += item.get("quantity") or 1
            copies[item["catalogue_id"]] += 1
    first_seen = first_seen_times(connection)
    level_curve, hero_level = known_value(connection, REQUIRED_LEVEL), known_value(connection, HERO_LEVEL)
    finley = known_value(connection, FINLEY_PLACE) or ""
    cards = []
    for item in items:
        card = item_card(item, item_types.get(item["catalogue_id"]), limits, names, activities, gem_effects)
        card["key"] = item_key(item["source_kind"], item["raw_fields"]) or item["owned_id"]
        card["newAt"] = first_seen.get(card["key"])
        card["owned"] = copies[item["catalogue_id"]]
        card["merchantPlace"] = finley if card["merchant"] == FINLEY else ""
        card.update(required_level(card["slot"], item["raw_fields"].get("creationLevel"), level_curve, hero_level))
        if card["place"] == "trade":
            card["price"] = [{**cost, "held": held[cost["id"]]} for cost in card["price"]]
            card["affordable"] = bool(card["price"]) and all(cost["held"] >= cost["count"] for cost in card["price"])
            for cost in card["price"]:
                del cost["id"]
        cards.append(card)
    return {"items": cards, "save": _save_copy(items)}


def item_card(
    item: dict[str, Any],
    item_type: str | None = None,
    limits: dict[str, dict[str, Any]] | None = None,
    names: dict[str, str] | None = None,
    activities: dict[str, dict[str, str | None]] | None = None,
    gem_effects: dict[str, str] | None = None,
) -> dict[str, object]:
    raw = item.get("raw_fields") or {}
    modifiers = item.get("modifier_rolls") or []
    place = _place(item.get("source_kind"), raw)
    item_level = (raw.get("itemLevel") or {}).get("value")
    rarity = (raw.get("itemState") or {}).get("value") or "common"
    gem_slots = raw.get("gemSlots") or 0
    effects = [
        _effect_with_limits(modifier, _build_modifier_display(modifier), _limits_of(modifier, limits or {}), item_level)
        for modifier in modifiers
    ]
    effects.sort(key=lambda effect: not effect["readable"])
    rolls = [effect["roll"] for effect in effects if effect["roll"] is not None]
    category = item.get("catalogue_category_slug")
    slot = slot_of(category, item_type)
    if rarity == "legendary" and slot not in (None, "ring"):
        gem_slots = max(gem_slots, LEGENDARY_GEM_SLOTS)
    return {
        "id": item["owned_id"],
        "catalogueId": item.get("catalogue_id"),
        "name": item.get("catalogue_display_name") or "Unknown item",
        "image": item.get("catalogue_image_path"),
        "rarity": rarity,
        "level": item_level,
        "quantity": item.get("quantity") or 1,
        "category": category,
        "type": type_name(category, item.get("catalogue_subcategory"), item_type),
        "gear": category in EQUIPMENT_ITEM_CATEGORIES,
        "slot": slot,
        "effects": effects,
        "exalted": any(modifier.get("exaltStacks") for modifier in modifiers),
        "potential": raw.get("potential") or 0,
        "gemSlots": gem_slots,
        "gems": [(names or {}).get(guid, "Unknown gem") for guid in raw.get("gems") or []],
        "gemEffects": [(gem_effects or {}).get(guid) for guid in raw.get("gems") or []],  # None when the app does not know it
        "runes": [(names or {}).get(guid, "Unknown rune") for guid in raw.get("runes") or []],
        "rerolls": raw.get("reRollCount") or 0,
        "roll": max(rolls, default=None),
        "rollWord": item_word({"effects": effects}),
        "place": place,
        "merchant": raw.get("merchant"),
        "stockLevel": raw.get("stockLevel"),
        "shopLevel": raw.get("shopLevel"),
        "price": raw.get("tradePrice") or [],
        "activity": rewarding_activity(str(raw.get("activityGuid")), raw.get("activityKind"), activities or {}),
    }


def required_level(slot: str | None, creation_level: int | None, curve: list[Any] | None, hero_level: int | None) -> dict[str, int | None]:
    """The hero level that an item needs. The heroLevel is there only when it is too low for the item.

    The game reads the curve at the level on which the item was made. How it rounds a fraction is not known.
    """
    if slot in (None, "ring", "offhand") or not creation_level or not curve:
        return {"requiredLevel": None, "heroLevel": None}
    needed = value_at_level(curve, creation_level)
    is_too_low = hero_level is not None and hero_level < int(needed)
    return {"requiredLevel": int(needed) if needed == int(needed) else None, "heroLevel": hero_level if is_too_low else None}


def type_name(category: str | None, subcategory: str | None, item_type: str | None = None) -> str:
    if item_type in SLOT_ITEM_TYPES:
        return SLOT_ITEM_TYPES[item_type]
    if slot_of(category, item_type) == "offhand":
        return "Off-hand"
    if category in CATEGORY_NAMES:
        return CATEGORY_NAMES[category]
    if category == "armor":
        return "Armour"
    raw = (subcategory or "").split(" / ")[-1] if category in {"weapons", "tools"} else ""
    if raw in WEAPON_NAMES:
        return WEAPON_NAMES[raw]
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw or category or "item").replace("-", " ").lower()
    if not words.endswith(KEEP_PLURAL):
        words = next((words[: -len(end)] + new for end, new in SINGULAR_ENDINGS if words.endswith(end)), words)
    return words.capitalize()


def merchant_pictures(ui_root: Path, merchants: Iterable[str]) -> dict[str, str]:
    return {
        merchant: f"assets/ui/{face_file_name(merchant)}"
        for merchant in merchants
        if (ui_root / face_file_name(merchant)).is_file()
    }


def _enchantment_limits(connection: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    limits = {}
    for row in connection.execute("select raw_identifiers, modifier_data from catalogue_items where record_type = 'enchantment-ref'"):
        data = json.loads(row["modifier_data"])
        if "fits" in data:
            for identifier in json.loads(row["raw_identifiers"]):
                if identifier.startswith("assetGuid:"):
                    limits[identifier] = data
    return limits


def _limits_of(modifier: dict[str, Any], limits: dict[str, dict[str, Any]]) -> dict[str, Any]:
    found = (limits[identifier] for identifier in modifier.get("raw_identifiers") or [] if identifier in limits)
    return next(found, {"fits": 0, "group": 0})


def _effect_with_limits(
    modifier: dict[str, Any], shown: dict[str, Any], limits: dict[str, Any], item_level: int | None
) -> dict[str, object]:
    effect = {**_effect(modifier, shown), "fits": limits["fits"], "group": limits["group"], "kind": limits.get("enchantmentKind")}
    step = modifier.get("enchantmentLevel")  # an older save has no level, and its values had another curve
    curve = [] if step is None else limits.get("valueCurve") or []
    shows_no_number = effect["readable"] and "{" not in str(modifier.get("template") or modifier.get("display_name"))
    is_flat = bool(curve) and curve[0][1] == curve[-1][1]
    effect["fixed"] = bool(shown.get("fixed")) or shows_no_number or is_flat
    effect.update(word=None, roll=None)
    if effect["fixed"]:
        return effect
    if item_level is not None and curve and limits.get("levelLimits"):
        judged = judge_step(step, item_level, curve, limits["levelLimits"])
        best = {name: _format_numeric(judged[name], limits.get("valueKind")) for name in ("levelBest", "gameBest")}
        return {**effect, **judged, **best}
    return effect if effect["score"] is None else {**effect, **judge_score(effect["score"])}


def _gem_and_rune_names(connection: sqlite3.Connection) -> dict[str, str]:
    rows = connection.execute(
        "select display_name, raw_identifiers from catalogue_items where category_slug in ('gems', 'runes')"
    )
    return {
        identifier.removeprefix("assetGuid:"): row["display_name"]
        for row in rows
        for identifier in json.loads(row["raw_identifiers"])
        if identifier.startswith("assetGuid:")
    }


def _gem_effects(connection: sqlite3.Connection) -> dict[str, str]:
    rows = connection.execute("select raw_identifiers, modifier_data from catalogue_items where category_slug = 'gems'")
    return {
        str(asset_guid(json.loads(row["raw_identifiers"]))): show_numbers_as_x(text)
        for row in rows
        if (text := json.loads(row["modifier_data"]).get("effectText"))
    }


def _place(source_kind: str | None, raw: dict[str, Any]) -> str:
    if source_kind == VENDOR_TRADE:
        return "trade"
    if source_kind == VENDOR_BUYBACK:
        return "sold"
    if source_kind == VENDOR_STOCK:
        return "later" if raw.get("inStock") is False else "shop"
    if source_kind == REWARD:
        return "reward"
    if source_kind == "realm":
        return "stash" if str(raw.get("itemPath") or "").startswith("PersistentInventories") else "quest"
    slot = ((raw.get("stats") or {}).get("values") or {}).get("slot")
    return "bag" if slot is None else "equipped"


def _effect(modifier: dict[str, Any], shown: dict[str, Any]) -> dict[str, object]:
    template = str(modifier.get("template") or modifier.get("display_name") or "")
    key, label = _clean_modifier_display_name(template, template).lower(), show_numbers_as_x(template)
    known = not (modifier.get("decodeStatus") == "owned_roll_not_decoded" and modifier.get("template") is None)
    if not known:
        label = template = "One effect that the app cannot read yet"
        key = label.lower()
    value, note = str(shown.get("displayText") or ""), ""
    value = value.split(" (range ")[0]
    if found := BONUS_NOTE.search(value):
        value, note = value[: found.start()], f"Shown {found[1]}"
    readable = shown.get("status") == "decoded" or bool(note)
    value = value if readable and "{" in template else ""
    limits = shown.get("range") or {}
    score = None if shown.get("fixed") else _modifier_quality_score(modifier, shown)
    return {
        "key": key,
        "label": label,
        "text": show_numbers_as_x(PLACEHOLDER.sub(value, template, count=1)) if value else label,
        "value": value,
        "range": None if score is None else limits.get("displayText"),
        "score": None if score is None else round(score * 100),
        "note": note,
        "bad": modifier.get("polarity") == "negative",
        "readable": known,
    }


def _save_copy(items: list[dict[str, Any]]) -> dict[str, object] | None:
    copies = {Path(item["source_file_copy"]) for item in items}
    times = [path.stat().st_mtime for path in copies if path.is_file()]
    return {"savedAt": max(times)} if times else None
