from __future__ import annotations

import json
import re
import sqlite3

from .database import _clean_modifier_display_name, _is_junk_catalogue_row, show_numbers_as_x
from .equipment import slot_of
from .player_items import type_name


ENEMY_ONLY = "enemyAffixes"
EFFECT_KINDS = {"enchantment": "Enchantment", "facet": "Trait", "gem": "Gem effect"}
ENCHANTMENT_RARITIES = {0: "magical", 1: "plagued", 3: "legendary"}  # 2 is a plagued drawback and 4 an old trait, so no wish
RAW_NAME = re.compile(r"^[a-z]+(?:[A-Z][a-z0-9]*)+$")


def lookup(connection: sqlite3.Connection) -> dict[str, object]:
    items = []
    effects: dict[str, dict[str, object]] = {}
    rows = connection.execute(
        """
        select catalogue_id, record_type, display_name, category_slug, subcategory, item_type, image_path,
               raw_identifiers, modifier_data
        from catalogue_items
        where record_type in ('item', 'rune', 'enhancement')
        order by display_name collate nocase
        """
    ).fetchall()
    for row in map(dict, rows):
        data = json.loads(row["modifier_data"])
        if row["record_type"] != "enhancement":
            if row["item_type"] and not RAW_NAME.match(row["display_name"]) and not _is_junk_catalogue_row(row):
                items.append(_item(row, data))
            continue
        kind = EFFECT_KINDS.get(str(data.get("modifierSubtype")))
        if kind is None or ENEMY_ONLY in str(data.get("descriptionId")):
            continue
        label = _clean_modifier_display_name(data.get("template"), row["display_name"])
        effect = effects.setdefault(
            label.lower(),
            {
                "id": label.lower(),
                "name": show_numbers_as_x(str(data.get("template") or label)),
                "type": kind,
                "ranges": [],
            },
        )
        if (shown := _range(data)) and shown not in effect["ranges"]:
            effect["ranges"].append(shown)
    return {
        "items": items,
        "effects": sorted(effects.values(), key=lambda effect: str(effect["id"])),
        "enchantments": _enchantments(connection),
    }


def _enchantments(connection: sqlite3.Connection) -> list[dict[str, object]]:
    """The enchantments a build can ask for, with the item types that each one fits."""
    found: dict[tuple[str, str], dict[str, object]] = {}
    for row in connection.execute("select modifier_data from catalogue_items where record_type = 'enchantment-ref'"):
        data = json.loads(row["modifier_data"])
        rarity = ENCHANTMENT_RARITIES.get(data.get("enchantmentKind"))
        key = effect_key(data)
        if rarity and key and data["fits"]:
            entry = found.setdefault((key, rarity), {"key": key, "label": effect_label(data), "rarity": rarity, "fits": 0})
            entry["fits"] = int(entry["fits"]) | data["fits"]
    return sorted(found.values(), key=lambda entry: str(entry["key"]))


def enchantment_labels(connection: sqlite3.Connection) -> dict[str, object]:
    return {str(entry["key"]): entry["label"] for entry in _enchantments(connection)}


def effect_key(data: dict[str, object]) -> str:
    """Builds, donors and planner links find each other by this key, and saved builds hold it. Do not change it."""
    return _clean_modifier_display_name(data.get("effectText"), "").lower()


def effect_label(data: dict[str, object]) -> str:
    label = show_numbers_as_x(str(data.get("effectText") or "").strip())
    return label[:1].upper() + label[1:]


def _item(row: dict[str, object], data: dict[str, object]) -> dict[str, object]:
    return {
        "id": row["catalogue_id"],
        "name": row["display_name"],
        "image": row["image_path"],
        "category": row["category_slug"],
        "slot": slot_of(row["category_slug"], row["item_type"]),
        "type": type_name(row["category_slug"], row["subcategory"], row["item_type"]),
        "description": re.sub(r"\{\d+\}", "…", str(data.get("description") or "")),
    }


def _range(data: dict[str, object]) -> str | None:
    limits = data.get("range")
    if not isinstance(limits, dict) or limits.get("min") is None or limits.get("max") is None:
        return None
    unit = "%" if data.get("valueKind") == "percent" else ""
    low, high = (f"{limits[end]:g}{unit}" for end in ("min", "max"))
    return low if low == high else f"{low} to {high}"
