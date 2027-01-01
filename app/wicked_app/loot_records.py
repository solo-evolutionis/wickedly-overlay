from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, NamedTuple


# The numbers are those of the game: the type of an item, and the groups that its loot lists ask for.
WEAPON, SHIELD, ARMOUR, RUNE, OFFHAND, MELEE, RANGED, MAGIC, ONE_HANDED, TWO_HANDED, GEM, RING = 1, 22, 23, 34, 41, 42, 43, 44, 45, 46, 60, 68
QUIVER, CERIM_RUNE = 118, 113
WEAPON_GROUPS = {
    5: 2, 7: 8, 8: 7, 9: 4, 10: 15, 11: 6, 12: 18, 13: 20, 14: 19, 15: 143, 16: 9, 17: 92, 18: 93, 19: 94, 20: 95, 21: 96, 22: 97, 23: 98,
    24: 13, 25: 11, 26: 16, 27: 99, 28: 10, 29: 12, 30: 14, 32: 3, 33: 104, 34: 106, 35: 107, 36: 108, 37: 109, 38: 110, 39: 111, 40: 112, 41: 67,
}  # fmt: skip
SHIELD_GROUPS = {31: 100, 33: 101, 34: 102}
ARMOUR_GROUPS = {1: 25, 2: 24, 3: 26, 4: 27}
MATERIAL_GROUPS = {1: 87, 2: 88, 3: 89, 4: 90}
RUNE_GROUPS = {5: RUNE, 9: CERIM_RUNE}
FIRST_GEM_GROUP = 120
WAND, STAFF, TOME = 13, 14, 38
OFFHAND_HAND_TYPE, BOW_HAND_TYPE, ONE_HANDED_HAND_TYPE = 4, 5, 1


class LootItem(NamedTuple):
    drop_level: int
    is_random_loot: bool
    groups: frozenset[int]


class LootEntry(NamedTuple):
    """One line of a loot list: a fixed item, or a group of items of some tiers."""

    item: int | None
    group: int | None
    tiers: tuple[int, int] | None
    rarities: int


class StockTable(NamedTuple):
    loot_lists: list[int]
    items: list[int]
    tables: list[int]


@dataclass
class LootRecords:
    """The records of the game that say where items come from. Each one points to others by id."""

    items: dict[int, LootItem] = field(default_factory=dict)
    loot_lists: dict[int, list[LootEntry]] = field(default_factory=dict)
    stock_tables: dict[int, StockTable] = field(default_factory=dict)
    stock_of_director: dict[int, int] = field(default_factory=dict)
    offers_of_director: dict[int, list[int]] = field(default_factory=dict)
    rewards: dict[int, int] = field(default_factory=dict)
    directors: dict[int, list[int]] = field(default_factory=dict)
    actions_of_rune: dict[int, list[int]] = field(default_factory=dict)
    actions_of_selection: dict[int, set[int]] = field(default_factory=dict)
    selections_of_weapon: dict[int, set[int]] = field(default_factory=dict)

    def add(self, guid: int, record: dict[str, Any]) -> None:
        if "LootEntries" in record:
            self.loot_lists[guid] = [_loot_entry(loot["Loot"][1]) for entry in record["LootEntries"] for loot in entry["Loots"]]
        elif "DropFrequency" in record and "CanBeDropped" in record:
            self.items[guid] = LootItem(record["DropLevel"], record["CanBeDropped"] and record["DropFrequency"]["RawValue"] > 0, _groups(record))
            if record.get("Actions"):
                self.actions_of_rune[guid] = _linked_ids(record["Actions"])
        elif "AdditionalLoot" in record and "AdditionalTables" in record:
            loot_lists = (record["AdditionalLoot"] or {}).get("Sources")
            items = [entry["Item"]["ItemData"] for entry in record["Items"] or []]
            self.stock_tables[guid] = StockTable(_linked_ids(loot_lists), _linked_ids(items), _linked_ids(record["AdditionalTables"]))
        elif "RewardTable" in record:
            self.stock_of_director[guid] = linked_id(record["RewardTable"])
        elif "TradeOffers" in record:
            self.offers_of_director[guid] = _linked_ids(record["TradeOffers"])
        elif "RewardItem" in record:
            self.rewards[guid] = linked_id(record["RewardItem"])
        elif "SelectionData" in record:
            selections = (record["SelectionData"] or {}).values()
            self.actions_of_selection[guid] = {linked_id(entry["Action"]) for selection in selections for entry in selection["Actions"] or []}
        elif "Armaments" in record:
            self.directors = {linked_id(activity["AssetId"]): _linked_ids(activity["DirectorStrategies"]) for activity in record["Activities"]}
            for armament in record["Armaments"]:
                for weapon in _linked_ids(armament["Weapons"]):
                    self.selections_of_weapon.setdefault(weapon, set()).add(linked_id(armament["ActionSelection"]))


def linked_id(reference: Any) -> int | None:
    return ((reference or {}).get("Id") or {}).get("Value")


def _linked_ids(references: Any) -> list[int]:
    return [guid for reference in references or [] if (guid := linked_id(reference))]


def _loot_entry(loot: dict[str, Any]) -> LootEntry:
    details = loot.get("ItemDetails") or {}
    tiers = (details["MinItemTier"], details["MaxItemTier"]) if details.get("ControlItemTier") else None
    return LootEntry(linked_id(loot.get("SpecificItem")), loot.get("Filter"), tiers, details.get("AvailableItemRarities") or 0)


def _groups(record: dict[str, Any]) -> frozenset[int]:
    kind, hand = record["ItemType"] or {}, record.get("HandType")
    if family := record.get("FamilyType"):
        return frozenset({GEM, FIRST_GEM_GROUP + family.bit_length() - 1})
    if armour := kind.get("ArmourType"):
        return frozenset({ARMOUR, ARMOUR_GROUPS[armour], MATERIAL_GROUPS[kind["MaterialType"]]})
    if kind.get("TrinketType"):
        return frozenset({RING})
    if rune := RUNE_GROUPS.get(kind.get("CustomItemType")):
        return frozenset({rune})
    if shield := kind.get("ShieldType"):
        return frozenset({SHIELD, OFFHAND, SHIELD_GROUPS[shield]})
    if kind.get("QuiverType"):
        return frozenset({QUIVER, OFFHAND})
    weapon = kind.get("WeaponType")
    if weapon not in WEAPON_GROUPS:
        return frozenset()
    magic = {MAGIC} if weapon in (WAND, STAFF, TOME) else set()
    if hand == OFFHAND_HAND_TYPE:
        return frozenset({OFFHAND, WEAPON_GROUPS[weapon], *magic})
    reach = magic or ({RANGED} if hand == BOW_HAND_TYPE else {MELEE})
    return frozenset({WEAPON, WEAPON_GROUPS[weapon], ONE_HANDED if hand == ONE_HANDED_HAND_TYPE else TWO_HANDED, *reach})
