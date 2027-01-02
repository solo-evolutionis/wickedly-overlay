from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

import msgpack
import zstandard

from .game_build import GAME_DATA_DIR, find_save_dictionary
from .loot_records import LootRecords, linked_id


RULES_HEADER_SIZE = 1 << 20
CURVE_HEADER_SIZE = 2
CURVE_POINT = struct.Struct("<qq")
FIXED_POINT_ONE = 65536
TWO_HANDED_HAND_TYPES = {2, 5}  # two-handed melee weapon, bow
WEAPON_HAND_TYPES = {1, *TWO_HANDED_HAND_TYPES}  # armour and off-hand items have a class too
ADDITIVE = 0
# Stats that the game shows as a plain number when they are added; every other stat is shown as a percentage.
FLAT_HERO_STATS = {0, 1, 2, 4, 32, 46, 53, 84}
POISE_HERO_STATS = {12, 14, 55}
FLAT_ITEM_STATS = {12}
FLAT_SCALE, POISE_SCALE, PERCENT_SCALE = 1, 10, 100
ITEM_STAT_MODIFIER = bytes.fromhex("3c643c6d")
FLAT_AMOUNT = bytes.fromhex("37c023")
REQUIRED_LEVEL, ITEM_LEVEL, TIER = CURVES = ("LevelRequirementsScalingCurve", "ItemUpgradeLevelProgressionCurve", "TierProgressionCurve")


@dataclass(frozen=True)
class EnchantmentValues:
    curve: tuple[tuple[float, float], ...]
    value_kind: str
    doubles_on_two_handed: bool = False

    def as_modifier_data(self) -> dict[str, object]:
        first, last = self.curve[0][1], self.curve[-1][1]
        return {
            "range": {"min": min(first, last), "max": max(first, last)},
            "valueKind": self.value_kind,
            "qualityDirection": "inverse" if last < first else "direct",
            "valueCurve": [list(point) for point in self.curve],
            "doublesOnTwoHanded": self.doubles_on_two_handed,
        }


@dataclass(frozen=True)
class GameRules:
    enchantments: dict[int, EnchantmentValues] = field(default_factory=dict)
    modifiers: dict[int, EnchantmentValues] = field(default_factory=dict)
    enchantment_modifiers: dict[int, int] = field(default_factory=dict)
    two_handed_items: frozenset[int] = frozenset()
    weapon_classes: dict[int, int] = field(default_factory=dict)
    trade_costs: dict[int, list[list[int]]] = field(default_factory=dict)
    enchantment_limits: dict[int, dict[str, Any]] = field(default_factory=dict)
    gem_enchantments: dict[int, set[int]] = field(default_factory=dict)
    character_classes: dict[int, dict[str, Any]] = field(default_factory=dict)
    first_talks: dict[int, list[list[int]]] = field(default_factory=dict)
    curves: dict[str, list[list[float]]] = field(default_factory=dict)
    loot: LootRecords | None = None


def value_at_level(curve: list[Any] | tuple[Any, ...], level: int) -> float:
    if level <= curve[0][0]:
        return curve[0][1]
    for (start_level, start), (end_level, end) in pairwise(curve):
        if level <= end_level:
            return round(start + (end - start) * (level - start_level) / (end_level - start_level), 2)
    return curve[-1][1]


def read_game_rules(game_install: Path) -> GameRules | None:
    path = game_install / GAME_DATA_DIR / "StreamingAssets" / "quantumDatabase.bin"
    if not path.is_file():
        return None
    with path.open("rb") as source:
        header = source.read(RULES_HEADER_SIZE)
        start = header.find(zstandard.FRAME_HEADER)
        if start < 0:
            raise ValueError("no compressed section found")
        dictionary_id = zstandard.get_frame_parameters(header[start:]).dict_id
        dictionary = find_save_dictionary(game_install, dictionary_id)
        if dictionary is None:
            raise ValueError(f"dictionary {dictionary_id} not found")
        source.seek(start)
        decompressor = zstandard.ZstdDecompressor(dict_data=zstandard.ZstdCompressionDict(dictionary))
        return parse_game_rules(decompressor.stream_reader(source))


def parse_game_rules(stream: Any) -> GameRules:
    unpacker = msgpack.Unpacker(
        stream,
        strict_map_key=False,
        ext_hook=lambda _code, data: data,
        read_size=RULES_HEADER_SIZE,
        max_buffer_size=1 << 28,
    )
    enchantments: dict[int, dict[str, Any]] = {}
    modifiers: dict[int, list[Any]] = {}
    two_handed_items: set[int] = set()
    weapon_classes: dict[int, int] = {}
    trade_costs: dict[int, list[list[int]]] = {}
    character_classes: dict[int, dict[str, Any]] = {}
    gem_enchantments: dict[int, set[int]] = {}
    level_limits: dict[str, list[list[float]]] = {}
    first_talks: dict[int, list[list[int]]] = {}
    curves: dict[str, list[list[float]]] = {}
    loot: LootRecords | None = LootRecords()
    for _ in range(unpacker.read_array_header()):
        _type_id, record = unpacker.unpack()
        guid = record.get("Identifier", {}).get("Guid", {}).get("Value")
        try:
            if loot:
                loot.add(guid, record)
        except Exception as error:  # a new game build can change these records; the enchantment values still work
            print(f"Where items come from could not be read from quantumDatabase.bin ({error!r})")
            loot = None
        curves.update({name: [list(point) for point in _curve_points(record[name])] for name in CURVES if name in record})
        if record.get("HandType") in WEAPON_HAND_TYPES and record.get("CharacterClass"):
            weapon_classes[guid] = record["CharacterClass"]
        if "ModifierDataRef" in record and "DropLevel" in record:
            enchantments[guid] = record
        elif isinstance(record.get("Modifiers"), list):
            modifiers[guid] = record["Modifiers"]
        elif isinstance(record.get("Enchants"), dict):
            gem_enchantments[guid] = {linked_id(enchantment) for enchantment in record["Enchants"].values()}
        elif record.get("HandType") in TWO_HANDED_HAND_TYPES:
            two_handed_items.add(guid)
        elif "Cost" in record and "RewardItem" in record:
            trade_costs[guid] = [[linked_id(cost["RequiredItem"]), cost["RequiredItemCount"]] for cost in record["Cost"]]
        elif "ItemLevelToEnchantmentsLevelMax" in record:
            level_limits = {
                "min": [list(point) for point in _curve_points(record["ItemLevelToEnchantmentsLevelMin"])],
                "max": [list(point) for point in _curve_points(record["ItemLevelToEnchantmentsLevelMax"])],
            }
        elif "Traits" in record and "Runes" in record:
            character_classes[guid] = {
                "number": record["Class"],
                "traits": [[linked_id(entry["Trait"]), entry["Cost"]] for entry in record["Traits"]],
                "runes": [[linked_id(entry["Rune"]), entry["Cost"]] for entry in record["Runes"]],
            }
        elif "Intro" in record and "InteractionData" in record:
            for activity in _restock_activities(record):
                first_talks.setdefault(activity, []).extend(_first_talks(record))

    enchantment_modifiers = {guid: linked_id(record["ModifierDataRef"]) for guid, record in enchantments.items()}
    modifier_values = {
        guid: EnchantmentValues(*found)
        for guid, entries in modifiers.items()
        if (found := _first_values(entries, modifiers))
    }
    return GameRules(
        enchantments={
            guid: EnchantmentValues(values.curve, values.value_kind, bool(enchantments[guid]["TwoHandedDoubleScaling"]))
            for guid, modifier_guid in enchantment_modifiers.items()
            if (values := modifier_values.get(modifier_guid))
        },
        modifiers=modifier_values,
        enchantment_modifiers=enchantment_modifiers,
        two_handed_items=frozenset(two_handed_items),
        weapon_classes=weapon_classes,
        trade_costs=trade_costs,
        enchantment_limits={
            guid: {
                "fits": record["ItemType"],
                "group": record["GroupType"],
                "enchantmentKind": record["Type"],
                "levelLimits": level_limits,
            }
            for guid, record in enchantments.items()
            if "ItemType" in record
        },
        gem_enchantments=gem_enchantments,
        character_classes=character_classes,
        first_talks={activity: talks for activity, talks in first_talks.items() if talks},
        curves=curves,
        loot=loot,
    )


def _first_talks(merchant: dict[str, Any]) -> list[list[int]]:
    """The world events, with their states, that the game sets when you talk to a merchant."""
    tasks = [talk.get("Tasks") or {} for talk in merchant["Intro"] or []]
    return [
        [event["Id"]["Value"], state]
        for task in tasks
        for event, state in zip(task.get("WorldEvents") or [], task.get("WorldEventStates") or [])
    ]


def _restock_activities(merchant: dict[str, Any]) -> set[int]:
    options = (merchant["InteractionData"] or {}).get("Options") or []
    shops = [option.get("VendorRestockActivitySetup") or {} for option in options]
    return {activity["Id"]["Value"] for shop in shops for activity in shop.get("VendorRestockLevelActivities") or []}


def template_shows_value(template: object) -> bool:
    return re.search(r"\{0\}(?!\s*seconds)", str(template or ""), re.IGNORECASE) is not None


def add_game_rules(
    items: list[dict[str, Any]], rules: GameRules, modifier_templates: dict[int, str]
) -> list[dict[str, Any]]:
    modifier_templates = {**modifier_templates, **_templates_with_status(items, rules, modifier_templates)}
    variants: dict[tuple[str, str], list[EnchantmentValues]] = {}
    for guid in rules.enchantment_modifiers.values():
        if (values := rules.modifiers.get(guid)) and (template := modifier_templates.get(guid)):
            variants.setdefault((template, values.value_kind), []).append(values)
    return [_with_game_rules(item, rules, modifier_templates, variants) for item in items]


def _templates_with_status(
    items: list[dict[str, Any]], rules: GameRules, modifier_templates: dict[int, str]
) -> dict[int, str]:
    """The game shares one text, "gain {1} on Parry", between statuses. Only the enchantment id names the status."""
    found = {}
    for item in items:
        status = re.match(r"gain([A-Z][a-z]+)On", str((item.get("modifier_data") or {}).get("enchantmentId")))
        modifier_guid = rules.enchantment_modifiers.get(asset_guid(item["raw_identifiers"]))
        template = modifier_templates.get(modifier_guid, "")
        if status and "chance to gain {1}" in template:
            found[modifier_guid] = template.replace("{1}", status[1])
    return found


def asset_guid(raw_identifiers: list[str]) -> int | None:
    return next(
        (int(text.removeprefix("assetGuid:")) for text in raw_identifiers if text.startswith("assetGuid:")),
        None,
    )


def _with_game_rules(
    item: dict[str, Any],
    rules: GameRules,
    modifier_templates: dict[int, str],
    variants: dict[tuple[str, str], list[EnchantmentValues]],
) -> dict[str, Any]:
    guid = asset_guid(item["raw_identifiers"])
    modifier_data = item.get("modifier_data") or {}
    if item["record_type"] == "item":
        weapon = {"characterClass": rules.weapon_classes[guid]} if guid in rules.weapon_classes else {}
        if guid in rules.two_handed_items:
            weapon["twoHanded"] = True
        if weapon:
            return {**item, "modifier_data": {**modifier_data, **weapon}}
        texts = {modifier_templates.get(rules.enchantment_modifiers.get(enchantment)) for enchantment in rules.gem_enchantments.get(guid, ())}
        if len(texts) == 1 and None not in texts:  # a gem that does not do the same in every item has no one text
            return {**item, "modifier_data": {**modifier_data, "effectText": texts.pop()}}
        return item

    if item["record_type"] == "enchantment-ref":
        template = modifier_templates.get(rules.enchantment_modifiers.get(guid))
        values = rules.enchantments.get(guid)
        modifier_data = {**modifier_data, **rules.enchantment_limits.get(guid, {}), "effectText": template}
        item = {**item, "modifier_data": modifier_data}
    elif modifier_data.get("modifierSubtype") == "enchantment":
        template = modifier_data.get("template")
        if "chance to gain {1}" in str(template) and guid in modifier_templates:
            template = modifier_templates[guid]
            item = {**item, "display_name": template, "modifier_data": {**modifier_data, "template": template}}
        values = rules.modifiers.get(guid)
    else:
        return item
    if values is None or not template_shows_value(template):
        return item
    value_data = values.as_modifier_data()
    if item["record_type"] != "enchantment-ref":  # one catalogue row stands for every variant with this text
        ranges = [
            variant.as_modifier_data()["range"] for variant in variants.get((template, values.value_kind), [values])
        ]
        value_data["range"] = {"min": min(r["min"] for r in ranges), "max": max(r["max"] for r in ranges)}
    if "{0}%" in template:
        value_data["valueKind"] = "percent"
    return {**item, "modifier_data": {**item["modifier_data"], **value_data}}


def _first_values(
    entries: list[Any], modifiers: dict[int, list[Any]], follow_link: bool = True
) -> tuple[tuple[tuple[float, float], ...], str] | None:
    if not entries or _has_chance(entries[0][1]):
        return None
    type_id, modifier = entries[0]
    if curve := _curve(modifier.get("ScalingData")):
        return _shown_values(curve, _stat_scale(type_id, modifier))
    effect = modifier.get("StatusPayload") or next(
        (payload for _type_id, payload in (modifier.get("Payload") or {}).get("Payloads") or []), None
    )
    if not effect:
        return None
    if amount := effect.get("Amount"):
        amount_type, amount_data = amount
        curve = _curve(amount_data.get("ScalingData"))
        return _shown_values(curve, FLAT_SCALE if amount_type.startswith(FLAT_AMOUNT) else PERCENT_SCALE)
    linked = modifiers.get(linked_id(effect.get("ModifierRef"))) or []
    # A linked modifier with several effects does not say which one the text shows.
    return _first_values(linked, modifiers, follow_link=False) if follow_link and len(linked) == 1 else None


def _has_chance(modifier: dict[str, Any]) -> bool:
    _type_id, event = modifier.get("Event") or (None, {})
    return bool((event.get("MetaConditions") or {}).get("Chance"))


def _stat_scale(type_id: bytes, modifier: dict[str, Any]) -> int:
    if modifier.get("AmountType") == ADDITIVE:
        return FLAT_SCALE
    if modifier.get("ModificationType") != ADDITIVE:
        return PERCENT_SCALE
    stat = modifier.get("StatType")
    if type_id.startswith(ITEM_STAT_MODIFIER):
        return FLAT_SCALE if stat in FLAT_ITEM_STATS else PERCENT_SCALE
    if stat in POISE_HERO_STATS:
        return POISE_SCALE
    return FLAT_SCALE if stat in FLAT_HERO_STATS else PERCENT_SCALE


def _shown_values(
    curve: list[tuple[float, float]], scale: int
) -> tuple[tuple[tuple[float, float], ...], str] | None:
    if len(curve) < 2:  # one point means a fixed effect, such as a class trait
        return None
    shown = tuple((level, round(abs(value) * scale, 2)) for level, value in curve)
    return shown, "percent" if scale == PERCENT_SCALE else "flat"


def _curve(scaling_data: Any) -> list[tuple[float, float]]:
    return _curve_points((scaling_data or {}).get("Scaling"))


def _curve_points(curve: Any) -> list[tuple[float, float]]:
    keys = (curve or {}).get("Keys") or b""
    return [
        (level / FIXED_POINT_ONE, value / FIXED_POINT_ONE)
        for level, value in CURVE_POINT.iter_unpack(keys[CURVE_HEADER_SIZE:])
    ]
