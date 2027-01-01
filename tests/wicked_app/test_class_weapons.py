import pytest

from app.wicked_app.builds import build_advice
from app.wicked_app.class_weapons import ClassWeapons
from app.wicked_app.item_sources import ItemSources
from tests.wicked_app.test_answers import _card


ROW = {"place": "", "level": None, "last_level": None, "rarities": 15, "price": None}
WEAPONS = {7: [{"id": f"item:{name}", "name": name, "image": None} for name in ("axe", "pike", "club")]}


def _weapon(name, place="bag", **fields):
    return _card(name, place=place, slot="weapon", image=None, **fields)


def _best(*cards, rows=None):
    return ClassWeapons(WEAPONS, list(cards), ItemSources(rows, cards)).best(7)


@pytest.mark.parametrize(
    ("cards", "name"),
    [
        ([_weapon("axe", level=9), _weapon("pike", "equipped")], "pike"),
        ([_weapon("axe", "shop", level=9), _weapon("pike")], "pike"),
        ([_weapon("axe", "later", stockLevel=3, shopLevel=2), _weapon("pike", "shop")], "pike"),
        ([_weapon("axe", "later", stockLevel=5, shopLevel=2, level=9), _weapon("pike", "later", stockLevel=3, shopLevel=2)], "pike"),
        ([_weapon("axe", heroLevel=4, requiredLevel=9, level=9), _weapon("pike", "shop")], "pike"),
        ([_weapon("axe", level=2), _weapon("pike", level=3)], "pike"),
        ([_weapon("sword", "equipped"), _weapon("pike")], "pike"),
    ],
    ids=["worn", "owned", "for sale", "first shop level", "level of the player", "item level", "other class"],
)
def test_the_easiest_weapon_of_the_class_comes_first(cards, name):
    assert _best(*cards)["name"] == name


def test_a_weapon_that_is_too_high_says_when_you_can_use_it():
    assert _best(_weapon("axe", heroLevel=4, requiredLevel=9))["where"] == "It is in your bag. Your level is 4. You can wear it at level 9."


def test_without_a_weapon_in_the_save_the_best_known_source_is_there():
    rows = {"item:axe": [{**ROW, "kind": "loot", "level": 2}], "item:pike": [{**ROW, "kind": "shop", "place": "Anna", "level": 6}], "item:club": [{**ROW, "kind": "shop", "place": "Anna", "level": 3}]}

    assert _best(rows=rows) == {"cardId": None, "name": "club", "image": None, "where": "Anna can have it in stock from shop level 3."}
    assert _best() is None


def test_the_locked_traits_of_a_class_share_one_weapon():
    traits = [{"id": "1", "name": "Calm", "cost": 100, "unlocked": False}, {"id": "2", "name": "Focus", "cost": 200, "unlocked": False}, {"id": "3", "name": "Rest", "cost": 50, "unlocked": True}]
    mage = {"number": 7, "name": "Mage", "points": 120, "traits": traits, "runes": []}
    build = {"pieces": [], "traits": [{"id": trait["id"], "name": trait["name"]} for trait in traits]}

    advice = build_advice(build, [_weapon("axe", "equipped")], [mage], weapons=WEAPONS)

    [entry] = advice["traitWeapons"]
    assert (entry["class"], entry["traits"], entry["points"], entry["cost"], entry["weapon"]["name"]) == ("Mage", ["Calm", "Focus"], 120, 300, "axe")
    assert [step["action"] for step in advice["steps"]] == ["Unlock", "Earn points"]
    assert advice["steps"][1]["where"] == "Mage class trait, 200 points. You have 120. Use axe. You wear it now. Keep using it."
    mage["points"] = 300
    assert build_advice(build, [], [mage], weapons=WEAPONS)["traitWeapons"] == []
