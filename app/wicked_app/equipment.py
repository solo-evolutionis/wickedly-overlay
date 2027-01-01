from __future__ import annotations

from typing import Any


# The numbers are the item type flags of the game's enchantment records.
SLOT_FLAGS = {
    "weapon": 2,
    "bow": 4,
    "body": 8,
    "helmet": 16,
    "trousers": 32,
    "gloves": 64,
    "ring": 128,
    "shield": 256,
    "offhand": 7168,
}
ARMOUR_SLOTS = {"HelmDataAsset": "helmet", "BodyDataAsset": "body", "PantsDataAsset": "trousers", "GlovesDataAsset": "gloves"}
CATEGORY_SLOTS = {"weapons": "weapon", "quivers": "bow", "rings": "ring", "shields": "shield"}


def slot_of(category: str | None, item_type: str | None) -> str | None:
    if item_type in ARMOUR_SLOTS:
        return ARMOUR_SLOTS[item_type]
    if category in CATEGORY_SLOTS:
        return CATEGORY_SLOTS[category]
    return "offhand" if category == "other-items" and item_type == "WeaponStaticDataAsset" else None


def fits_slot(flags: int | None, slot: str) -> bool:
    return bool((flags or 0) & SLOT_FLAGS[slot])


HAVE, NOW, LATER = 0, 1, 2
SHOP_PLACES = {"shop", "trade"}  # the stock of a merchant
PLACE_TIERS = {"equipped": HAVE, "bag": HAVE, "stash": HAVE, "quest": HAVE, "shop": NOW, "sold": NOW}


def tier(card: dict[str, Any]) -> int:
    """If the player has this card, can get it now, or has to wait for it."""
    if card["place"] == "trade":
        return NOW if card.get("affordable") else LATER
    return PLACE_TIERS.get(card["place"], LATER)


def level_note(card: dict[str, Any]) -> str:
    if card.get("heroLevel") is None:
        return ""
    return f"Your level is {card['heroLevel']}. {'You can wear it at level ' + str(card['requiredLevel']) if card['requiredLevel'] else 'That is too low for this item'}."


def wear_tier(card: dict[str, Any]) -> int:
    return LATER if level_note(card) else tier(card)
