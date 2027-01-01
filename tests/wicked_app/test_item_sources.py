import pytest

from app.wicked_app.database import connect_database, initialize_database, item_sources, replace_item_sources
from app.wicked_app.game_rules import ITEM_LEVEL, TIER, GameRules
from app.wicked_app.item_sources import NOT_KNOWN, NOT_READ_YET, PLACES_CHECKED_ON_BUILD, ItemSources, source_rows
from app.wicked_app.loot_records import LootRecords


HAT, SHIELD, RING, SCABBARD, BLADE, RUNE, SECRET = range(1, 8)
CHEST_IN_THE_BLACK_TRENCH, DARAK = 1725085963558019252, 1671226740967705319
ALL, WHITE, PLAGUED, LEGENDARY = 15, 1, 4, 8
ARMOUR, HELMET = 23, 25
CURVES = {TIER: [[1, 1], [8, 2], [21, 3], [51, 6]], ITEM_LEVEL: [[1, 1], [11, 4], [51, 20]]}


def _ref(guid):
    return {"Id": {"Value": guid}}


def _item(loot, guid, *, level=21, can_drop=True, actions=(), **kind):
    loot.add(
        guid,
        {"DropLevel": level, "CanBeDropped": can_drop, "DropFrequency": {"RawValue": 1}, "ItemType": kind, "HandType": 0, "Actions": [_ref(action) for action in actions]},
    )


def _loot_list(loot, guid, *entries):
    loots = [
        {"Loot": [0, {"SpecificItem": _ref(item) if item else None, "Filter": group, "ItemDetails": {"AvailableItemRarities": rarities, "ControlItemTier": bool(tiers), "MinItemTier": tiers[0] if tiers else 0, "MaxItemTier": tiers[1] if tiers else 0}}]}
        for item, group, rarities, tiers in entries
    ]
    loot.add(guid, {"LootEntries": [{"Loots": loots}]})


def _shop(loot, activities, name, *entries):
    """One stock of a shop: the activity, its director, its table and its loot list."""
    activity = 1000 + 10 * len(activities)
    director, table, loot_list = activity + 1, activity + 2, activity + 3
    activities[activity] = name
    loot.directors[activity] = [director]
    loot.add(director, {"RewardTable": _ref(table)})
    loot.add(table, {"AdditionalLoot": {"Sources": [_ref(loot_list)]}, "AdditionalTables": [], "Items": []})
    _loot_list(loot, loot_list, *entries)


@pytest.fixture
def game():
    loot, activities = LootRecords(), {}
    _item(loot, HAT, ArmourType=1, MaterialType=1)
    _item(loot, SHIELD, can_drop=False, ShieldType=33)
    _item(loot, RING, can_drop=False, TrinketType=1)
    _item(loot, SCABBARD, can_drop=False)
    _item(loot, BLADE, can_drop=False, WeaponType=5)
    _item(loot, RUNE, can_drop=False, CustomItemType=5, actions=[70])
    _item(loot, SECRET, can_drop=False)
    for level in (2, 4, 6):
        _shop(loot, activities, f"miraAndMeriLevel{level}RestockActivity", *([(None, HELMET, WHITE, (3, 3))] if level != 2 else [(None, HELMET, WHITE, (1, 2))]))
    _shop(loot, activities, "seneschalRestockActivity", (None, ARMOUR, PLAGUED | LEGENDARY, None))
    _loot_list(loot, CHEST_IN_THE_BLACK_TRENCH, (RING, None, ALL, None))
    _loot_list(loot, DARAK, (SCABBARD, None, ALL, None))
    _loot_list(loot, 500, (None, HELMET, ALL, None))
    activities[900] = "finleyRestockActivity"
    loot.directors[900] = [901]
    loot.add(901, {"TradeOffers": [_ref(902)]})
    loot.add(902, {"RewardItem": _ref(SHIELD)})
    loot.add(60, {"SelectionData": {"0": {"Actions": [{"Action": _ref(70)}]}}})
    loot.selections_of_weapon[BLADE] = {60}
    return GameRules(trade_costs={902: [[SCABBARD, 1]]}, curves=CURVES, loot=loot), activities


CATALOGUE = [
    {"catalogue_id": name.lower(), "display_name": name, "record_type": "rune" if name == "Rune" else "item", "raw_identifiers": [f"assetGuid:{guid}"]}
    for guid, name in enumerate(("Hat", "Shield", "Ring", "Scabbard", "Blade", "Rune", "Secret"), start=1)
]


def _sources(game, cards=(), build=PLACES_CHECKED_ON_BUILD):
    rules, activities = game
    rows = {}
    for row in source_rows(rules, CATALOGUE, activities, build):
        rows.setdefault(row["item"], []).append(row)
    return ItemSources(rows, cards)


@pytest.mark.parametrize(
    ("item", "rarity", "line"),
    [
        ("shield", "any", "Finley trades it for 1 Scabbard. You have 0."),
        ("ring", "magical", "In a royal chest in the Black Trench."),
        ("scabbard", "any", "Falstead Darak in the Black Trench can drop it."),
        ("rune", "any", "Comes with Blade."),
        ("hat", "any", "Mira and Meri can have it in stock from shop level 4."),
        ("hat", "plagued", "The Seneschal can have it in stock."),
        ("hat", "magical", "Random loot, item level 8 and up."),
        ("secret", "any", NOT_KNOWN),
        (None, "any", NOT_KNOWN),
    ],
)
def test_one_line_says_the_best_source(game, item, rarity, line):
    assert _sources(game).line(item, rarity) == line


def test_a_trade_counts_what_you_have(game):
    scabbard = {"place": "bag", "catalogueId": "scabbard", "quantity": 2, "merchant": None, "shopLevel": None}

    assert _sources(game, [scabbard]).line("shield") == "Finley trades it for 1 Scabbard. You have 2."


def test_a_shop_with_another_rarity_says_so():
    shop = {"kind": "shop", "place": "Mira and Meri", "level": 4, "last_level": None, "rarities": WHITE, "price": None}

    assert ItemSources({"hat": [shop]}).line("hat", "plagued") == "Mira and Meri can have it in stock from shop level 4, common only."


def test_stock_of_a_lower_shop_level_does_not_come_back():
    shop = {"kind": "shop", "place": "Eleanor", "level": 3, "last_level": 4, "rarities": WHITE, "price": None}
    card = {"place": "shop", "catalogueId": "x", "quantity": 1, "merchant": "Eleanor"}

    assert ItemSources({"gem": [shop]}, [{**card, "shopLevel": 2}]).line("gem") == "Eleanor can have it in stock at shop levels 3 and 4."
    assert ItemSources({"gem": [shop]}, [{**card, "shopLevel": 5}]).line("gem") == NOT_KNOWN


def test_a_place_that_was_checked_on_another_game_build_says_so(game):
    line = _sources(game, build=PLACES_CHECKED_ON_BUILD + 1).line("ring")

    assert line == f"In a royal chest in the Black Trench, in game build {PLACES_CHECKED_ON_BUILD}."


def test_the_sources_are_stored_and_replaced(game, tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    rules, activities = game

    for _read in range(2):
        replace_item_sources(connection, source_rows(rules, CATALOGUE, activities, None))

    [trade] = item_sources(connection)["shield"]
    assert trade["price"] == [{"item": "scabbard", "name": "Scabbard", "count": 1}]


def test_before_the_game_is_read_again_the_source_is_not_said_to_be_unknown():
    assert ItemSources().line("hat") == NOT_READ_YET
    assert source_rows(GameRules(), CATALOGUE, {}, None) == []
