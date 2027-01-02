from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.wicked_app.api import create_app
from app.wicked_app.builds import TRAIT_NAMES, build_advice
from app.wicked_app.database import connect_database, replace_character_classes, replace_class_progress, set_known_value
from app.wicked_app.equipment import SLOT_FLAGS
from app.wicked_app.item_card import ItemCard
from app.wicked_app.key_lists import KeyList
from app.wicked_app.pickups import PickupOverlay
from app.wicked_app.settings import AppSettings


EVERY_SLOT = sum(SLOT_FLAGS.values())


def _effect(key, score=50, fits=EVERY_SLOT, group=0):
    return {"key": key, "label": key.title(), "score": score, "fits": fits, "group": group, "kind": 0, "readable": True, "bad": False}


def _card(card_id, slot="helmet", place="bag", effects=(), **fields):
    return {
        "id": card_id,
        "catalogueId": f"item:{card_id}",
        "name": card_id,
        "slot": slot,
        "place": place,
        "rarity": "magical",
        "level": 1,
        "quantity": 1,
        "effects": list(effects),
        "exalted": False,
        "gemSlots": 0,
        "gems": [],
        "runes": [],
        **fields,
    }


def _piece(slot="helmet", effects=(), **fields):
    wanted = [{"key": key, "label": key.title()} for key in effects]
    return {"slot": slot, "catalogueId": None, "name": "", "rarity": "magical", "effects": wanted, "gems": [], "runes": [], **fields}


def _advice(pieces, cards, classes=()):
    return build_advice({"pieces": pieces}, cards, list(classes))


def _statuses(advice, piece=0):
    return {effect["key"]: effect["status"] for effect in advice["pieces"][piece]["effects"]}


def test_a_donor_of_another_item_type_is_used_when_the_enchantment_fits():
    base = _card("cap", place="equipped", effects=[_effect("armor")])
    donor = _card("mace", slot="weapon", effects=[_effect("health")])

    advice = _advice([_piece(effects=["armor", "health"])], [base, donor])

    assert _statuses(advice) == {"armor": "done", "health": "have"}
    assert advice["cards"]["cap"]["word"] == "Keep"
    assert advice["cards"]["mace"]["word"] == "Donor"
    assert advice["embers"] == {"need": 1, "held": 0}
    assert (advice["done"], advice["total"]) == (2, 3)


@pytest.mark.parametrize(
    "donor",
    [
        _card("donor", slot="gloves", effects=[_effect("health", fits=SLOT_FLAGS["gloves"])]),
        _card("donor", slot="gloves", rarity="plagued", effects=[_effect("health")]),
        _card("donor", slot="ring", effects=[_effect("health")]),
        _card("donor", slot="gloves", place="equipped", effects=[_effect("health")]),
        _card("donor", slot="gloves", effects=[_effect("health", group=8)]),
    ],
    ids=["does not fit", "other rarity", "ring", "worn", "same group"],
)
def test_a_donor_that_breaks_a_rule_is_not_used(donor):
    base = _card("cap", place="equipped", effects=[_effect("healing", group=8)])

    advice = _advice([_piece(effects=["health"])], [base, donor])

    assert _statuses(advice) == {"health": "missing"}
    assert "donor" not in advice["cards"]


@pytest.mark.parametrize(
    ("place", "embers", "is_now", "note"),
    [
        ("bag", 0, False, "Keep as donor. Needs an Essence Ember. Moving the enchantment destroys this item."),
        ("shop", 0, False, "Needs an Essence Ember. Moving the enchantment destroys this item."),
        ("bag", 1, True, "Moving the enchantment destroys this item."),
        ("shop", 1, True, "Moving the enchantment destroys this item."),
        ("later", 1, False, "Moving the enchantment destroys this item."),
    ],
)
def test_a_donor_is_for_now_only_with_an_essence_ember(place, embers, is_now, note):
    donor = _card("donor", slot="gloves", place=place, effects=[_effect("health")])
    ember = _card("ember", slot=None, name="Essence Ember", quantity=embers)

    advice = _advice([_piece(effects=["health"])], [_card("cap", place="equipped"), donor, ember])

    assert (advice["pieces"][0]["effects"][0]["isNow"], advice["cards"]["donor"]["note"]) == (is_now, note)


def test_an_exalted_item_takes_no_enchantments():
    base = _card("cap", exalted=True)

    advice = _advice([_piece(effects=["health"])], [base, _card("donor", slot="gloves", effects=[_effect("health")])])

    assert "locked" in advice["pieces"][0]["effects"][0]["note"]


def test_one_donor_gives_one_enchantment():
    donor = _card("both", slot="gloves", effects=[_effect("health"), _effect("focus")])
    only_health = _card("one", slot="gloves", effects=[_effect("health", score=1)])

    advice = _advice([_piece(effects=["health", "focus"])], [_card("cap"), donor, only_health])

    donors = {effect["key"]: effect["cardId"] for effect in advice["pieces"][0]["effects"]}
    assert donors == {"health": "one", "focus": "both"}
    assert advice["embers"]["need"] == 2


def test_the_right_rarity_for_sale_beats_an_owned_copy_of_the_wrong_rarity():
    piece = _piece(catalogueId="item:cap", effects=["health"])
    owned = _card("cap", rarity="common", place="equipped")
    for_sale = _card("sold cap", catalogueId="item:cap", place="shop")
    later = _card("late cap", catalogueId="item:cap", place="later")

    assert _advice([piece], [owned, later])["pieces"][0]["base"]["cardId"] == "cap"
    assert _advice([piece], [owned, later, for_sale])["cards"] == {"sold cap": {"kind": "wear", "word": "Buy", "detail": "For your build: helmet", "note": "", "parts": []}}


def test_two_pieces_never_share_one_item():
    ring = _card("band", slot="ring")

    advice = _advice([_piece("ring"), _piece("ring", catalogueId="item:band")], [ring])

    assert [piece["base"]["status"] for piece in advice["pieces"]] == ["missing", "done"]


def test_shop_verdicts_say_buy_trade_or_wait():
    pieces = [_piece("ring", ["health"]), _piece("bow", catalogueId="item:bow"), _piece("shield", catalogueId="item:shield")]
    cards = [
        _card("plain ring", slot="ring", place="equipped"),
        _card("good ring", slot="ring", place="shop", effects=[_effect("health")]),
        _card("useless ring", slot="ring", place="shop"),
        _card("bow", slot="bow", place="trade", affordable=True, merchant="Finley", price=[]),
        _card("shield", slot="shield", place="later", merchant="Filmore", stockLevel=3, shopLevel=2),
    ]

    verdicts = _advice(pieces, cards)["cards"]

    assert {card_id: verdict["word"] for card_id, verdict in verdicts.items()} == {
        "plain ring": "Keep",
        "good ring": "Buy",
        "bow": "Trade",
        "shield": "Wait",
    }


def test_gems_and_runes_are_counted_once_and_runes_name_their_class():
    ruby = {"id": "item:ruby", "name": "Ruby"}
    piece = _piece("weapon", gems=[ruby, ruby], runes=[{"id": "", "name": "Dash"}, {"id": "", "name": "Bolt"}])
    storm = {
        "number": 7,
        "name": "Stormbringer",
        "points": 50,
        "traits": [],
        "runes": [{"name": "Dash", "cost": 100, "unlocked": False}, {"name": "Bolt", "cost": 100, "unlocked": True}],
    }

    needs = _advice([piece], [_card("sword", slot="weapon", gemSlots=2), _card("ruby", slot=None)], [storm])["pieces"][0]

    assert [gem["status"] for gem in needs["gems"]] == ["have", "missing"]
    assert [rune["status"] for rune in needs["runes"]] == ["missing", "have"]
    assert needs["runes"][0]["note"] == "Stormbringer class rune, 100 points. You have 50."


def test_a_legendary_cannot_get_other_enchantments():
    sword = _card("sword", slot="weapon", place="equipped", rarity="legendary", effects=[_effect("parry")])
    axe = _card("axe", slot="weapon", rarity="legendary", effects=[_effect("health")])

    advice = _advice([_piece("weapon", ["parry", "health"], catalogueId="item:sword", rarity="legendary")], [sword, axe])

    assert _statuses(advice) == {"parry": "done"}
    assert advice["pieces"][0]["effectsNote"] == "A legendary keeps its own enchantments, so it cannot get Health."
    assert (advice["done"], advice["total"]) == (2, 2)
    assert "axe" not in advice["cards"]


def _gems(*names):
    return [{"id": f"item:{name.lower()}", "name": name} for name in names]


def _gem_plan(piece, *cards):
    [needs] = _advice([piece], list(cards))["pieces"]
    return [gem["name"] for gem in needs["gems"]], needs["makeRoom"] or needs["gemsNote"]


@pytest.mark.parametrize(
    ("item", "plan"),
    [
        ({"gemSlots": 2}, (["Ruby", "Opal"], "No slot left for Jet.")),
        ({"gemSlots": 1, "gems": ["Jet"]}, (["Jet"], "No slot left for Ruby and Opal.")),
        ({"gemSlots": 0}, ([], "No slot for Ruby, Opal and Jet.")),
        ({"gemSlots": 3, "gems": ["Onyx"]}, (["Ruby", "Opal", "Jet"], "Onyx is in the slot now. At Eleanor choose Destroy, never Extract. Extract destroys the item.")),
        ({"gemSlots": 4, "gems": ["Onyx"]}, (["Ruby", "Opal", "Jet"], "")),
    ],
    ids=["build order", "gem in the item first", "no slots", "other gem", "room enough"],
)
def test_the_gems_follow_the_slots_of_the_item(item, plan):
    assert _gem_plan(_piece(gems=_gems("Ruby", "Opal", "Jet")), _card("cap", **item)) == plan


def test_a_gem_comes_out_of_a_common_item_without_a_loss():
    _names, note = _gem_plan(_piece(rarity="common", gems=_gems("Ruby")), _card("cap", rarity="common", gemSlots=1, gems=["Onyx"]))

    assert note == "Onyx is in the slot now. Eleanor can take it out, and you keep both."


def test_an_item_that_is_not_there_yet_shows_its_gems():
    wanted = _gems("Ruby", "Opal")

    assert _gem_plan(_piece(gems=wanted)) == (["Ruby", "Opal"], "")
    assert _gem_plan(_piece(gems=wanted, rarity="legendary")) == (["Ruby"], "No slot left for Opal.")


def test_a_gem_without_a_slot_takes_no_gem_from_another_item():
    pieces = [_piece(gems=_gems("Ruby")), _piece("gloves", gems=_gems("Ruby"))]
    ruby = _card("Ruby", slot=None, catalogueId="item:ruby")

    advice = _advice(pieces, [_card("cap"), _card("mitts", slot="gloves", gemSlots=1), ruby])

    assert [[gem["status"] for gem in piece["gems"]] for piece in advice["pieces"]] == [[], ["have"]]
    assert (advice["done"], advice["total"]) == (2, 3)


def test_the_parts_of_a_legendary_that_you_do_not_have_are_no_task():
    dash = {"id": "rune:dash", "name": "Dash"}
    sword = _piece("weapon", ["parry"], rarity="legendary", runes=[dash])

    [needs] = _advice([sword], [])["pieces"]
    assert (needs["effects"], needs["runes"], needs["total"]) == ([], [], 1)
    assert needs["effectsNote"] == needs["runesNote"] == "They come with the item, so there is nothing to add."

    [needs] = _advice([sword], [_card("blade", slot="weapon", rarity="legendary", effects=[_effect("parry")], runes=["Bolt"])])["pieces"]
    assert needs["runesNote"] == "It has Bolt. A legendary keeps its own runes, so it cannot get Dash."


def test_each_part_has_its_picture_and_what_a_gem_does():
    facts = {"item:ruby": {"image": "ruby.png", "does": "Max Health increased"}, "item:cap": {"image": "cap.png", "does": ""}}
    build = {"pieces": [_piece(catalogueId="item:cap", name="Cap", gems=_gems("Ruby", "Opal"))]}

    [needs] = build_advice(build, [], [], facts=facts)["pieces"]

    assert (needs["image"], needs["slot"]) == ("cap.png", "Helmet")
    assert [(gem["image"], gem["does"]) for gem in needs["gems"]] == [("ruby.png", "Max Health increased"), (None, "")]


def test_builds_are_saved_and_one_is_active(tmp_path: Path):
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))
    first = client.post("/api/builds", json={"name": "Storm", "pieces": [{"slot": "helmet"}]}).json()
    second = client.post("/api/builds", json={"name": "Tank"}).json()

    assert first["advice"]["total"] == 1
    assert [(build["name"], build["active"]) for build in second["builds"]] == [("Storm", False), ("Tank", True)]

    storm_id, tank_id = (build["id"] for build in second["builds"])
    renamed = client.post("/api/builds", json={"id": storm_id, "name": "Storm two"}).json()
    assert [build["name"] for build in renamed["builds"]] == ["Storm two", "Tank"]
    remaining = client.delete(f"/api/builds/{tank_id}").json()
    assert [(build["name"], build["active"]) for build in remaining["builds"]] == [("Storm two", True)]
    assert client.post("/api/builds", json={"id": 99, "name": "Lost"}).status_code == 404
    assert client.post("/api/builds", json={"name": "Bad", "pieces": [{"slot": "hat"}]}).status_code == 422


def test_a_changed_build_draws_the_lists_again_but_shows_no_pickup_card(tmp_path: Path, monkeypatch):
    woken = []
    monkeypatch.setattr(KeyList, "save_was_read", lambda self: woken.append(self._name))
    monkeypatch.setattr(ItemCard, "save_was_read", lambda self: woken.append("item card"))
    monkeypatch.setattr(PickupOverlay, "save_was_read", lambda self: woken.append("pickup card"))
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))

    [build] = client.post("/api/builds", json={"name": "Storm"}).json()["builds"]
    client.post(f"/api/builds/{build['id']}/activate")
    client.delete(f"/api/builds/{build['id']}")

    assert woken == ["shop list", "build list", "item card"] * 3


def test_class_progress_joins_the_game_and_the_save(tmp_path: Path):
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))
    connection = connect_database(tmp_path / "data" / "wicked.sqlite3")
    replace_character_classes(connection, {7: "frostMageClass", 1: "frostmageReworkTraitGlacialEcho"}, {7: {"number": 8, "traits": [[1, 150]], "runes": [[2, 100]]}})
    replace_class_progress(connection, [{"number": 8, "points": 245, "earned": 895, "unlocked": ["1"]}])
    connection.commit()

    [frost] = client.get("/api/builds").json()["classes"]

    assert (frost["name"], frost["points"], frost["earned"]) == ("Frost Mage", 245, 895)
    assert frost["traits"][0]["name"] == "Glacial Echo"

    client.post("/api/builds", json={"name": "Frost", "traits": [{"id": "1", "name": "Glacial Echo"}]})
    set_known_value(connection, TRAIT_NAMES, {"frostmageReworkTraitGlacialEcho": "Veil of Rime"})
    answer = client.get("/api/builds").json()

    assert answer["classes"][0]["traits"][0]["name"] == answer["builds"][0]["traits"][0]["name"] == "Veil of Rime"
    assert [entry["unlocked"] for entry in (*frost["traits"], *frost["runes"])] == [True, False]


def test_class_rows_come_from_the_character_save(monkeypatch):
    from types import SimpleNamespace

    from app.wicked_app import cerimal

    classes = {"Classes": [{"Class": 9, "CurrentPoints": 42, "TotalPoints": 100, "UnlockedTraits": [{"Id": 5}], "UnlockedRunes": []}]}
    monkeypatch.setattr(cerimal, "_document_content_payload", lambda *_: b"")
    monkeypatch.setattr(cerimal, "_parse_schema", lambda *_: None)
    monkeypatch.setattr(cerimal, "_parse_root_field", lambda *_: classes)
    character = SimpleNamespace(root_type="Quantum.CharacterContents", schema=b"")

    assert cerimal.class_progress_from_cerimal_document(character) == [{"number": 9, "points": 42, "earned": 100, "unlocked": ["5"]}]
    assert cerimal.class_progress_from_cerimal_document(SimpleNamespace(root_type="Quantum.RealmContents")) == []


def test_any_rarity_takes_the_copy_that_the_player_has():
    owned = _card("hood", place="equipped", rarity="plagued")
    for_sale = _card("shop hood", place="shop", rarity="common", catalogueId="item:hood")

    advice = _advice([_piece(rarity="any", catalogueId="item:hood", name="Hood")], [for_sale, owned])

    assert advice["pieces"][0]["base"] == {"status": "done", "cardId": "hood", "note": ""}
    assert "shop hood" not in advice["cards"]


def test_a_piece_that_asks_for_nothing_is_no_progress():
    worn = _card("hat", place="equipped")

    advice = _advice([_piece(rarity="any"), _piece("gloves", ["health"])], [worn])

    assert (advice["done"], advice["total"], advice["anyItem"]) == (0, 2, ["helmet"])
    assert advice["cards"] == {}
