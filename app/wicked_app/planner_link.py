from __future__ import annotations

import base64
import binascii
import json
import re
import sqlite3
from typing import Any

from .builds import TRAIT_NAMES, trait_name
from .database import known_value
from .equipment import fits_slot, slot_of
from .game_rules import asset_guid
from .lookup import RAW_NAME, effect_key, effect_label
from .merchants import readable_name


LINK_MAX_LENGTH = 8000
BUILD_NAME_LENGTH = 80
TRAIT_COUNT = 6
SLOT_COUNT = 15
RARITIES = ("any", "magical", "plagued", "legendary")  # white asks for no enchantment, so every copy will do
ENCHANTMENT_RARITIES = {"any": (), "magical": ("magical",), "plagued": ("magical", "plagued"), "legendary": ("legendary",)}
MAIN_HAND = 0
CLASS_SPELLINGS = {"stormbringer": "storm-bringer"}  # the planner writes the other classes as the game does
ARMOUR_PLACES = {"helm": "helmet", "body": "body", "gloves": "gloves", "pants": "trousers"}
ARMOUR_KINDS = ("Any", "Plate", "Mesh", "Leather", "Cloth")
NOT_COMPLETE = "The link is damaged or not complete. Copy it again."


def read_planner_link(connection: sqlite3.Connection, look: dict[str, Any], text: str) -> dict[str, Any]:
    """Turn a No Muffins planner link into a build that is not saved yet, and name what was left out."""
    link = _decode(_code_of(text))
    if not look["items"]:
        raise ValueError("The app has not read the game yet. Open Settings and read the game first.")
    known = _known_ids(connection, look)
    enchantments = {(entry["key"], entry["rarity"]): entry for entry in look["enchantments"]}
    pieces, notes = [], []
    unnamed: list[str] = []
    unknown = 0
    has_tools = False

    def find(kind: str, numbers: list[int]) -> list[dict[str, Any]]:
        nonlocal unknown
        wanted = [number for number in numbers if number]
        found = [known[kind][number] for number in wanted if number in known[kind]]
        unknown += len(wanted) - len(found)
        unnamed.extend(entry["name"] for entry in found if kind in ("item", "rune") and entry.get("unnamed"))
        return found

    for gear in link["gear"]:
        for item in find("item", [gear["item"]]):
            # The game files an unnamed weapon under other items, so the place in the link decides.
            slot = "weapon" if gear["place"] == MAIN_HAND and item["slot"] == "offhand" else item["slot"]
            if slot is None:
                has_tools = True
                continue
            rarity = RARITIES[gear["rarity"]]
            effects, skipped = {}, []
            for wanted in find("enchantment", gear["enchantments"]):
                entries = [enchantments.get((wanted["key"], allowed)) for allowed in ENCHANTMENT_RARITIES[rarity]]
                entry = next((entry for entry in entries if entry and fits_slot(entry["fits"], slot)), None)
                if entry:
                    effects[entry["key"]] = {"key": entry["key"], "label": entry["label"]}
                else:
                    skipped.append(wanted["label"].rstrip("."))
            shown_name = item["name"] or f"Any {slot}"
            if skipped:
                notes.append(f"Left out for {shown_name}, because a build here cannot ask for it: {'; '.join(skipped)}")
            if item.get("kind", "Any") != "Any":
                notes.append(f"{shown_name}: the build asks for {item['kind'].lower()} armour. The app cannot check that.")
            pieces.append(
                {
                    "slot": slot,
                    "catalogueId": item["id"],
                    "name": item["name"],
                    "image": item["image"],
                    "rarity": rarity,
                    "effects": list(effects.values()),
                    "gems": [{"id": gem["id"], "name": gem["name"]} for gem in find("item", gear["gems"])],
                    "runes": [{"id": rune["id"], "name": rune["name"]} for rune in find("rune", gear["runes"])],
                }
            )
    traits = find("trait", link["traits"])
    if unnamed:
        names = ", ".join(dict.fromkeys(unnamed))
        notes.append(f"The game has no proper name yet for {names}. You may not be able to find this in the game.")
    if unknown:
        notes.append(f"{unknown} {'part' if unknown == 1 else 'parts'} of the link could not be found in your version of the game.")
    left_out = [name for name, is_there in (("cores", any(link["cores"])), ("tools", has_tools)) if is_there]
    if left_out:
        notes.append(f"The link also has {' and '.join(left_out)}. The app does not show these.")
    return {"build": {"name": link["name"], "pieces": pieces, "traits": traits}, "notes": notes}


def _code_of(text: str) -> str:
    text = text.strip()
    if len(text) > LINK_MAX_LENGTH:
        raise ValueError("This text is too long for a build link.")
    code = re.sub(r"[&#].*$", "", re.sub(r"^.*[#&?]b=", "", text))
    if code.startswith("NM3"):
        return code.removeprefix("NM3")
    if code.startswith(("NM2", "NRM1.")):
        raise ValueError("This is an older kind of link. Open it in the planner of No Muffins, choose Copy build link, and paste the new link here.")
    if re.match(r"NM\d", code):
        raise ValueError("This link is newer than the app can read. Look for an update of the app.")
    if "norestforthewicked.gg" in text:
        raise ValueError("This link holds only a number. The build itself stays on that website, so the app cannot read it.")
    if "/builds/" in text:
        raise ValueError("This link opens a page about a build. Choose Open in planner on that page, then Copy build link, and paste that link here.")
    raise ValueError("This is not a No Muffins planner link. Open a build in their planner, choose Copy build link, and paste it here.")


class _Bytes:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.position = 0

    def take(self, count: int) -> bytes:
        found = self.content[self.position : self.position + count]
        if len(found) < count:
            raise ValueError(NOT_COMPLETE)
        self.position += count
        return found

    def byte(self) -> int:
        return self.take(1)[0]

    def number(self) -> int:
        value = shift = 0
        while True:
            part = self.byte()
            value |= (part & 127) << shift
            shift += 7
            if part < 128:
                return value

    def id(self) -> int:
        return int.from_bytes(self.take(4), "little")


def _decode(code: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", code):
        raise ValueError(NOT_COMPLETE)
    try:
        content = _Bytes(base64.urlsafe_b64decode(code + "=" * (-len(code) % 4)))
        name = content.take(content.number()).decode()
    except (binascii.Error, UnicodeDecodeError) as error:
        raise ValueError(NOT_COMPLETE) from error
    content.number()  # level
    content.number()  # progress
    traits = [content.id() for _ in range(TRAIT_COUNT)]
    cores = [content.id() for _ in range(content.number())]
    places = content.number()
    if places >> SLOT_COUNT:
        raise ValueError(NOT_COMPLETE)
    gear = [{"place": place, **_gear(content)} for place in range(SLOT_COUNT) if places >> place & 1]
    return {"name": name.strip()[:BUILD_NAME_LENGTH], "traits": traits, "cores": cores, "gear": gear}


def _gear(content: _Bytes) -> dict[str, Any]:
    item = content.id()
    content.number()  # upgrade level
    rarity = content.byte() & 3
    content.byte()  # roll
    enchantments, gems = [], []
    for _ in range(content.number()):
        enchantments.append(content.id())
        content.number()  # level
        content.byte()  # exalted
    for _ in range(content.number()):
        gems.append(content.id())
        content.byte()  # exalted
    runes = [content.id() for _ in range(content.number())]
    return {"item": item, "rarity": rarity, "enchantments": enchantments, "gems": gems, "runes": runes}


def _link_id(text: str) -> int:
    """The 32-bit FNV-1a number that the planner uses in place of an id."""
    value = 0x811C9DC5
    for character in text:
        value = ((value ^ ord(character)) * 0x01000193) & 0xFFFFFFFF
    return value


def _hidden_item(row: sqlite3.Row) -> dict[str, Any]:
    """An item that the lists of the app leave out, most often because the game has no English name for it."""
    is_unnamed = bool(RAW_NAME.match(row["display_name"]))
    return {
        "id": row["catalogue_id"],
        "name": readable_name(row["display_name"]) if is_unnamed else row["display_name"],
        "image": row["image_path"],
        "slot": slot_of(row["category_slug"], row["item_type"]),
        "unnamed": is_unnamed,
    }


def _known_ids(connection: sqlite3.Connection, look: dict[str, Any]) -> dict[str, dict[int, Any]]:
    items = {item["id"]: item for item in look["items"]}
    known: dict[str, dict[int, Any]] = {"item": {}, "enchantment": {}, "rune": {}, "trait": {}}
    for place, slot in ARMOUR_PLACES.items():
        for kind in ARMOUR_KINDS:
            known["item"][_link_id(f"i:any:{place}:{kind}")] = {"id": None, "name": "", "image": None, "slot": slot, "kind": kind}
    runes = {}
    for row in connection.execute("select * from catalogue_items"):
        identifiers = json.loads(row["raw_identifiers"])
        guid = asset_guid(identifiers)
        if guid is None:
            continue
        if row["record_type"] == "enchantment-ref":
            data = json.loads(row["modifier_data"])
            if key := effect_key(data):
                known["enchantment"][_link_id(f"e:{guid}")] = {"key": key, "label": effect_label(data)}
        elif row["record_type"] in ("item", "rune"):
            item = items.get(row["catalogue_id"]) or _hidden_item(row)
            known["item"][_link_id(f"i:{guid}")] = item
            if row["record_type"] == "rune":
                runes[identifiers[0]] = item
    trait_names = known_value(connection, TRAIT_NAMES) or {}
    for row in connection.execute("select name, traits from character_classes"):
        class_name = re.sub(r"(?<=[a-z])(?=[A-Z])", "-", row["name"].removesuffix("Class")).lower()
        class_name = CLASS_SPELLINGS.get(class_name, class_name)
        known["rune"].update({_link_id(f"r:{class_name}:{name}"): rune for name, rune in runes.items()})
        for guid, _cost, name in json.loads(row["traits"]):
            known["trait"][_link_id(f"t:{name}")] = {"id": str(guid), "name": trait_name(name, trait_names)}
    return known
