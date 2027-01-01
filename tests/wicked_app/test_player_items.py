import json
from pathlib import Path

import pytest

from app.wicked_app.database import connect_database, initialize_database, upsert_catalogue_item, upsert_owned_item
from app.wicked_app.lookup import lookup
from app.wicked_app.player_items import item_card, player_items, required_level, type_name


def _database(tmp_path: Path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    return connection


def _catalogue(connection, slug: str, name: str, category: str = "weapons", **fields) -> str:
    catalogue_id = f"local:item:{slug}"
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": catalogue_id,
            "record_type": "item",
            "display_name": name,
            "category_slug": category,
            "subcategory": None,
            "item_type": "WeaponStaticDataAsset",
            "image_path": f"assets/catalogue/{slug}.png",
            "raw_identifiers": [slug],
            "modifier_data": {},
            **fields,
        },
    )
    return catalogue_id


def _owned(connection, catalogue_id: str, guid: int, *, save: str = "Character_1", rolls=(), quantity: int = 1, **raw) -> None:
    path = raw.setdefault("itemPath", f"Inventory[{guid}]")
    upsert_owned_item(
        connection,
        {
            "owned_id": f"owned:{path}",
            "source_file_copy": f"{save}.cerimal",
            "source_location": path,
            "raw_identifiers": [f"assetGuid:{guid}"],
            "raw_fields": {"asset_guid": guid, "itemState": {"status": "decoded", "value": "magical"}, **raw},
            "catalogue_id": catalogue_id,
            "quantity": quantity,
            "modifier_rolls": list(rolls),
        },
    )


def _places(connection) -> dict[str, str]:
    return {item["name"]: item["place"] for item in player_items(connection)["items"]}


def test_every_owned_item_is_listed_with_its_place(tmp_path: Path):
    connection = _database(tmp_path)
    slot = {"stats": {"status": "decoded", "values": {"slot": 0}}}
    _owned(connection, _catalogue(connection, "worn", "Worn Sword"), 1, **slot)
    _owned(connection, _catalogue(connection, "carried", "Carried Sword"), 2)
    _owned(connection, _catalogue(connection, "stored", "Stored Sword"), 3, save="Realm_1", itemPath="PersistentInventories[9].Inventory.Items[0]")
    _owned(connection, _catalogue(connection, "sold", "Sold Sword"), 4, save="Realm_1", storageKind="vendor_buyback")
    _owned(connection, _catalogue(connection, "later", "Later Sword"), 5, save="Realm_1", storageKind="vendor_stock", inStock=False)

    assert _places(connection) == {
        "Worn Sword": "equipped",
        "Carried Sword": "bag",
        "Stored Sword": "stash",
        "Sold Sword": "sold",
        "Later Sword": "later",
    }


def test_trade_counts_what_the_player_holds_but_not_what_a_shop_holds(tmp_path: Path):
    connection = _database(tmp_path)
    bone = _catalogue(connection, "bone", "Human Bone", "resources")
    _owned(connection, bone, 7, quantity=2)
    _owned(connection, bone, 7, quantity=50, save="Realm_1", itemPath="Shop[0]", storageKind="vendor_stock")
    for name, count in (("Cheap", 2), ("Dear", 3)):
        _owned(
            connection,
            _catalogue(connection, name.lower(), name),
            count,
            save="Realm_1",
            storageKind="vendor_trade",
            merchant="Irmgard",
            tradePrice=[{"id": 7, "count": count, "name": "Human Bone"}],
        )

    trades = {item["name"]: item for item in player_items(connection)["items"] if item["place"] == "trade"}

    assert (trades["Cheap"]["affordable"], trades["Dear"]["affordable"]) == (True, False)
    assert trades["Dear"]["price"] == [{"count": 3, "name": "Human Bone", "held": 2}]


def test_card_text_uses_the_rolled_value_and_scores_it(tmp_path: Path):
    connection = _database(tmp_path)
    roll = {
        "display_name": "Max Stamina increased by {0}",
        "template": "Max Stamina increased by {0}",
        "modifierSubtype": "enchantment",
        "currentValue": 8,
        "range": {"min": 5, "max": 15},
    }
    hidden = {"display_name": "Secret Blade0", "decodeStatus": "owned_roll_not_decoded"}
    _owned(connection, _catalogue(connection, "mace", "Mace"), 1, rolls=[hidden, roll])

    [card] = player_items(connection)["items"]

    assert [effect["text"] for effect in card["effects"]] == [
        "Max Stamina increased by 8",
        "One effect that the app cannot read yet",
    ]
    assert (card["roll"], card["effects"][0]["range"]) == (30, "5-15")


def test_value_before_a_bonus_is_marked(tmp_path: Path):
    connection = _database(tmp_path)
    roll = {
        "display_name": "Power increased by {0}",
        "template": "Power increased by {0}",
        "decodeStatus": "owned_roll_not_decoded",
        "baseValueText": "5% before the exalted and two-handed bonus",
    }
    _owned(connection, _catalogue(connection, "axe", "Axe"), 1, rolls=[roll])

    [effect] = player_items(connection)["items"][0]["effects"]

    assert (effect["text"], effect["score"]) == ("Power increased by 5%", None)
    assert effect["note"] == "Shown before the exalted and two-handed bonus"


def test_type_names_use_player_words():
    assert type_name("weapons", "2Handed / greatswords") == "Greatsword"
    assert type_name("weapons", "2Handed / staves") == "Staff"
    assert type_name("weapons", "1Handed / daggers") == "Daggers"
    assert type_name("armor", None, "HelmDataAsset") == "Helmet"
    assert type_name(None, None) == "Item"


def test_lookup_hides_enemy_effects_and_joins_the_same_effect(tmp_path: Path):
    connection = _database(tmp_path)
    _catalogue(connection, "mace", "Mace", modifier_data={"description": "Hits for {0}."})
    _catalogue(connection, "raw-name", "rawAssetName")
    for number, (description_id, limits) in enumerate(
        [("player.a", {"min": 5, "max": 15}), ("player.b", {"min": 10, "max": 30}), ("enemyAffixes.c", None)]
    ):
        _catalogue(
            connection,
            f"effect-{number}",
            "Max Health increased by {0}",
            "enchantments",
            record_type="enhancement",
            modifier_data={
                "template": "Max Health increased by {0}" if number < 2 else "Enemies hit for {0}",
                "modifierSubtype": "enchantment",
                "descriptionId": description_id,
                "range": limits,
                "valueKind": "percent",
            },
        )

    found = lookup(connection)

    assert [(item["name"], item["description"]) for item in found["items"]] == [("Mace", "Hits for ….")]
    assert [(effect["name"], effect["ranges"]) for effect in found["effects"]] == [
        ("Max Health increased by X", ["5% to 15%", "10% to 30%"])
    ]
    assert json.dumps(found)


LEVEL_LIMITS = {"min": [[1, 0], [4, 0], [30, 5]], "max": [[1, 3], [4, 3], [35, 10]]}


def _enchanted_card(item_level: int, *levels: int, curve=((0, 10), (10, 30)), **changes) -> dict[str, object]:
    rolls = [
        {"display_name": f"Stat {index} increased by {{0}}", "template": f"Stat {index} increased by {{0}}", "raw_identifiers": ["assetGuid:1"], "enchantmentLevel": level, "decodeStatus": "decoded", **changes}
        for index, level in enumerate(levels)
    ]
    raw_fields = {"itemLevel": {"status": "decoded", "value": item_level}}
    item = {"owned_id": "1", "source_kind": "character", "raw_fields": raw_fields, "modifier_rolls": rolls}
    limits = {"assetGuid:1": {"fits": 16, "group": 0, "valueCurve": curve, "valueKind": "percent", "levelLimits": LEVEL_LIMITS}}
    return item_card(item, limits=limits)


def test_the_card_judges_each_roll_and_the_item():
    card = _enchanted_card(3, 3, 0)

    assert [effect["word"] for effect in card["effects"]] == ["Level best", "Low"]
    assert (card["roll"], card["rollWord"]) == (100, "Level best on 1 of 2")
    assert (card["effects"][0]["levelBest"], card["effects"][0]["gameBest"]) == ("16%", "30%")


@pytest.mark.parametrize(
    ("rarity", "category", "saved", "shown"),
    [("legendary", "weapons", 0, 1), ("legendary", "weapons", 2, 2), ("legendary", "rings", 0, 0), ("magical", "weapons", 0, 0), ("common", "weapons", 1, 1)],
)
def test_a_legendary_has_a_gem_slot_that_the_save_does_not_name(rarity, category, saved, shown):
    item = {"owned_id": "one", "catalogue_category_slug": category, "raw_fields": {"itemState": {"value": rarity}, "gemSlots": saved}}

    assert item_card(item)["gemSlots"] == shown


def test_a_fixed_value_is_no_roll():
    card = _enchanted_card(3, 3, curve=((0, 20), (10, 20)))

    assert (card["roll"], card["rollWord"]) == (None, "")


def test_an_unknown_roll_gets_no_word():
    assert _enchanted_card(3, 3, enchantmentLevel=None)["rollWord"] == "Roll not known"


LEVEL_CURVE = [[1, 1], [4, 8], [8, 18], [13, 28]]


@pytest.mark.parametrize(
    ("slot", "creation_level", "hero_level", "required", "too_low_level"),
    [
        ("helmet", 8, 21, 18, None),
        ("helmet", 8, 17, 18, 17),
        ("helmet", 8, None, 18, None),
        ("helmet", 7, 15, None, None),
        ("helmet", 7, 14, None, 14),
        ("helmet", None, 1, None, None),
        ("ring", 8, 1, None, None),
        (None, 8, 1, None, None),
    ],
    ids=["whole", "too low", "no hero level", "rounding not known", "clearly too low", "old save", "ring", "gem"],
)
def test_the_required_level_is_shown_only_when_it_is_sure(slot, creation_level, hero_level, required, too_low_level):
    assert required_level(slot, creation_level, LEVEL_CURVE, hero_level) == {"requiredLevel": required, "heroLevel": too_low_level}


def test_old_data_has_no_required_level():
    assert required_level("helmet", 8, None, 21) == {"requiredLevel": None, "heroLevel": None}


def test_the_card_has_the_text_of_each_gem(tmp_path: Path):
    connection = _database(tmp_path)
    _catalogue(connection, "ruby", "Ruby", "gems", raw_identifiers=["ruby", "assetGuid:31"], modifier_data={"effectText": "Critical Damage increased by {0}"})
    wand = _catalogue(connection, "wand", "Wand")
    _owned(connection, wand, 5, gems=["31", "32"])

    [card] = [item for item in player_items(connection)["items"] if item["name"] == "Wand"]

    assert (card["gems"], card["gemEffects"]) == (["Ruby", "Unknown gem"], ["Critical Damage increased by X", None])
