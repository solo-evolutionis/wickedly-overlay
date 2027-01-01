import pytest

from app.wicked_app.builds import build_advice, wearable_items
from app.wicked_app.donors import donors_by_effect
from app.wicked_app.equipment import SLOT_FLAGS
from app.wicked_app.highlights import REASONS, item_answers


def _effect(key, score=30, **changes):
    effect = {"key": key, "label": key.title(), "text": f"{key} {score}", "score": score, "range": "5%-15%", "readable": True, "fixed": False, "bad": False, "word": "Low"}
    return {**effect, "fits": sum(SLOT_FLAGS.values()), "group": 0, "kind": 0, **changes}


SHOP_FACTS = {"merchant": "Mira", "price": [], "stockLevel": 3, "shopLevel": 2}


def _card(name, *effects, **changes):
    card = {"id": name, "key": name, "catalogueId": f"item:{name}", "name": name, "slot": "helmet", "type": "Helmet", "gear": True, "place": "bag", "rarity": "magical", "level": 3}
    return {**card, "quantity": 1, "owned": 0, "exalted": False, "gemSlots": 0, "gems": [], "runes": [], "rollWord": "", "effects": list(effects), **SHOP_FACTS, **changes}


def _piece(slot, *effects, **changes):
    wanted = [{"key": key, "label": key.title()} for key in effects]
    return {"slot": slot, "catalogueId": None, "name": "", "rarity": "magical", "effects": wanted, "gems": [], "runes": [], **changes}


RUBY = {"id": "item:ruby", "name": "ruby"}
WORN = _card("worn hat", _effect("focus"), place="equipped")
CREST = _piece("helmet", "health", "armour", catalogueId="item:crest", name="crest")
OWN_CREST = _card("crest", _effect("armour"))


def _advice(pieces, cards, other_build=()):
    protected = {card_id: "Storm" for card_id in wearable_items({"pieces": list(other_build)}, cards)}
    return build_advice({"pieces": pieces}, cards, [], protected)


def _answer(card, pieces, others=(WORN,), enabled=frozenset(REASONS) - {"enchanted"}, other_build=()):
    cards = [*others, card]
    return item_answers(cards, _advice(pieces, cards, other_build) if pieces else None, set(enabled))[card["key"]]


def _mitts(**changes):
    return _card("mitts", _effect("health"), **{"slot": "gloves", **changes})


def _ruby(**changes):
    return _card("ruby", slot=None, gear=False, **changes)


def _wand(**changes):
    return _card("wand", **{"slot": "weapon", "gems": ["ruby"], **changes})


WEAPON = _piece("weapon", gems=[RUBY])
GEM_CREST = {**CREST, "gems": [RUBY]}
ANY_CREST = {**CREST, "rarity": "any"}


@pytest.mark.parametrize(
    ("card", "pieces", "others", "expected"),
    [
        (_card("crest"), [CREST], [WORN], ("wear", "Wear", "For your build: helmet", ["build"])),
        (_card("crest", place="equipped"), [CREST], [], ("wear", "Keep", "For your build: helmet", ["build"])),
        (_card("crest", place="shop"), [CREST], [WORN], ("wear", "Buy", "For your build: helmet", ["build"])),
        (_card("crest", place="sold"), [CREST], [WORN], ("wear", "Buy back", "For your build: helmet", ["build"])),
        (_card("crest", place="reward"), [CREST], [WORN], ("wear", "Earn", "For your build: helmet", ["build"])),
        (_card("crest", place="later"), [CREST], [WORN], ("wear", "Wait", "For your build: helmet", ["build"])),
        (_card("crest", place="trade", affordable=True), [CREST], [WORN], ("wear", "Trade", "For your build: helmet", ["build"])),
        (_card("crest", place="trade", affordable=False), [CREST], [WORN], ("wear", "Save up", "For your build: helmet", ["build"])),
        (_card("new crest", _effect("armour"), _effect("health"), place="shop", catalogueId="item:crest"), [CREST], [OWN_CREST], ("wear", "Buy", "Better helmet: has 2 of 2", ["build"])),
        (_mitts(), [CREST], [OWN_CREST], ("donor", "Donor", "Donor for your helmet: Health", ["donor"])),
        (_mitts(place="shop"), [CREST], [OWN_CREST], ("donor", "Buy", "Donor for your helmet: Health", ["donor"])),
        (_mitts(rarity="plagued"), [ANY_CREST], [OWN_CREST], (None, "", "", [])),
        (_mitts(rarity="legendary"), [ANY_CREST], [WORN], ("look", "Legendary", "", ["legendary"])),
        (_mitts(slot="ring"), [CREST], [OWN_CREST], (None, "", "", [])),
        (_mitts(place="equipped"), [CREST], [OWN_CREST], (None, "", "", [])),
        (_card("mitts", _effect("health", kind=1), slot="gloves"), [CREST], [OWN_CREST], (None, "", "", [])),
        (_card("mitts", _effect("health", kind=2), slot="gloves"), [CREST], [OWN_CREST], (None, "", "", [])),
        (_card("hood", _effect("health"), _effect("armour")), [CREST], [WORN], ("wear", "Wear", "Until you have crest: has 2 of 2", ["build"])),
        (_card("hood", _effect("health"), _effect("armour"), place="shop"), [CREST], [WORN], ("wear", "Buy", "Wear it until you have crest: has 2 of 2", ["build"])),
        (_card("hood", _effect("health")), [CREST], [_card("cap", _effect("armour"), place="equipped")], ("donor", "Donor", "Donor for your helmet: Health", ["donor"])),
        (_card("hood", _effect("health")), [CREST], [WORN, _card("best", _effect("health"), _effect("armour"))], (None, "", "", [])),
        (_ruby(), [WEAPON], [WORN], ("part", "Keep", "For your weapon", ["build"])),
        (_ruby(place="shop"), [WEAPON], [WORN], ("part", "Buy", "For your weapon", ["build"])),
        (_wand(rarity="common"), [GEM_CREST], [WORN], ("gem", "Take the gem out", "ruby for your helmet", ["donor"])),
        (_wand(rarity="common", place="equipped"), [GEM_CREST], [WORN], ("gem", "Take the gem out", "ruby for your helmet", ["donor"])),
        (_wand(), [GEM_CREST], [WORN], ("gem", "Take the gem out", "ruby for your helmet", ["donor"])),
        (_wand(place="shop"), [GEM_CREST], [WORN], ("gem", "Buy", "ruby for your helmet", ["donor"])),
        (_wand(place="equipped"), [GEM_CREST], [WORN], (None, "", "", [])),
        (_wand(place="reward"), [GEM_CREST], [WORN], (None, "", "", [])),
        (_wand(rarity="legendary"), [GEM_CREST], [WORN], (None, "", "", [])),
        (_card("hat", _effect("focus", 90, word="High"), place="shop"), [CREST], [WORN], ("look", "Better than your worn hat", "High roll", ["better", "high"])),
        (_card("hat", _effect("focus", 90, word="High"), place="sold"), [CREST], [WORN], ("look", "Better than your worn hat", "High roll", ["better", "high"])),
        (_card("hat", level=9, place="reward"), None, [WORN], ("look", "Higher item level", "Level 9. You wear worn hat, level 3", ["higher-level"])),
        (_card("hat", level=9, place="later"), None, [WORN], (None, "", "", [])),
        (_card("hat", place="shop"), [CREST], [WORN], (None, "Skip", "Not in your build", [])),
        (_card("hat", place="shop", owned=2, rollWord="Low roll"), None, [WORN], (None, "Low roll", "You own 2", [])),
        (_card("hat", owned=2, rollWord="Low roll"), None, [WORN], (None, "Low roll", "", [])),
        (_card("hat", place="trade", affordable=True), None, [WORN], (None, "You can pay", "", [])),
        (_card("hat", place="trade", affordable=False), None, [WORN], (None, "Not yet", "", [])),
        (_card("stone", slot=None, gear=False), None, [WORN], (None, "", "", [])),
    ],
)
def test_every_kind_of_answer(card, pieces, others, expected):
    answer = _answer(card, pieces, others)

    assert (answer["kind"], answer["word"], answer["detail"], [reason["name"] for reason in answer["reasons"]]) == expected


@pytest.mark.parametrize(
    ("card", "pieces", "note"),
    [
        (_mitts(), [CREST], "Keep as donor. Needs an Essence Ember. Moving the enchantment destroys this item."),
        (_wand(rarity="common"), [GEM_CREST], "Take the gem out at Eleanor. You keep both. It costs 50 copper."),
        (_wand(rarity="plagued"), [GEM_CREST], "Taking the gem out destroys this item. It costs 50 copper."),
    ],
)
def test_the_answer_says_what_happens_to_the_item(card, pieces, note):
    assert _answer(card, pieces)["note"] == note


def test_gear_with_only_an_enchantment_says_how_strong_it_is():
    answer = _answer(_card("hat", _effect("health"), rollWord="Low roll"), None, enabled={"enchanted"})

    assert (answer["kind"], answer["word"], [reason["name"] for reason in answer["reasons"]]) == ("look", "Low roll", ["enchanted"])


def test_a_switch_takes_the_reason_away_and_keeps_the_advice():
    answer = _answer(_mitts(), [CREST], enabled=set(REASONS) - {"donor", "enchanted"})

    assert (answer["kind"], answer["word"], answer["reasons"]) == ("donor", "Donor", [])


@pytest.mark.parametrize(
    ("card", "pieces"),
    [(_mitts(), [CREST]), (_wand(), [GEM_CREST])],
    ids=["donor", "gem source"],
)
def test_an_item_of_another_build_is_not_taken_apart(card, pieces):
    other_build = [_piece(card["slot"], catalogueId=card["catalogueId"])]
    answer = _answer(card, pieces, other_build=other_build)
    [piece] = _advice(pieces, [WORN, card], other_build)["pieces"]

    assert answer["kind"] is None
    assert answer["note"] == "Do not take this item apart. Your build Storm can use it."
    assert f"{card['name']} has it, but your build Storm can use that item." in [need["note"] for need in (*piece["effects"], *piece["gems"])]


def test_a_common_item_of_another_build_can_give_its_gem():
    assert _answer(_wand(rarity="common"), [GEM_CREST], other_build=[_piece("weapon", catalogueId="item:wand")])["kind"] == "gem"


def _gem_source(*cards, pieces=(GEM_CREST,)):
    return [gem.get("cardId") for piece in _advice(list(pieces), [WORN, *cards])["pieces"] for gem in piece["gems"]]


def test_a_gem_comes_from_the_item_that_costs_least():
    loose, common, magical = _ruby(place="shop"), _wand(id="common", rarity="common", place="shop"), _wand(id="magical")

    assert _gem_source(magical, common, loose) == ["ruby"]
    assert _gem_source(magical, common) == ["common"]
    assert _gem_source(magical, _wand(id="sold", place="shop")) == ["magical"]


def test_a_gem_that_comes_later_waits_behind_one_that_can_come_out_now():
    later = _ruby(place="later")

    assert _gem_source(later, _wand(rarity="common")) == ["wand"]
    assert _gem_source(later) == ["ruby"]


def test_one_item_with_gems_fills_one_need():
    assert _gem_source(_wand(gems=["ruby", "ruby"], rarity="common"), pieces=[{**CREST, "gems": [RUBY, RUBY]}]) == ["wand", None]


def test_a_gem_stays_in_the_item_that_needs_it():
    gloves = _piece("gloves", catalogueId="item:mitts", gems=[RUBY])
    mitts = _mitts(rarity="common", gems=["ruby"])
    advice = _advice([WEAPON, {**gloves, "rarity": "common"}], [WORN, mitts])

    assert [gem["status"] for piece in advice["pieces"] for gem in piece["gems"]] == ["missing", "done"]


def test_a_donor_is_not_a_gem_source_too():
    assert _gem_source(_mitts(gems=["ruby"])) == [None]


def test_progress_counts_only_what_is_on_an_item_that_you_own():
    for_sale = _card("crest", _effect("armour"), place="shop", gems=["ruby"])
    [piece] = _advice([GEM_CREST], [for_sale])["pieces"]

    assert (piece["done"], piece["total"]) == (0, 4)
    assert [need["status"] for need in (piece["base"], *piece["effects"], *piece["gems"])] == ["get", "missing", "comes", "comes"]
    [piece] = _advice([GEM_CREST], [{**for_sale, "place": "bag"}])["pieces"]
    assert piece["done"] == 3


def test_the_build_says_what_to_wear_until_the_item_is_there():
    hoods = [_card("one", _effect("health")), _card("two", _effect("health"), _effect("armour"), place="shop"), _card("late", _effect("health"), place="later")]
    [piece] = _advice([CREST], [WORN, *hoods])["pieces"]

    assert [(need["cardId"], need["status"]) for need in piece["wear"]] == [("one", "have"), ("two", "get")]
    assert piece["effects"][0]["note"] == "one has it, but that is an item to wear."
    [piece] = _advice([CREST], [OWN_CREST, *hoods])["pieces"]
    assert piece["wear"] == []


def test_the_donor_finder_follows_the_same_rules():
    cards = [_mitts(), _card("band", _effect("health"), slot="ring"), _card("trait", _effect("health", kind=1)), _card("sword", _effect("health"), rarity="legendary"), _card("kept", _effect("health")), WORN]

    assert donors_by_effect(cards, {"kept"}) == {"health": ["mitts"]}


@pytest.mark.parametrize(
    ("card", "pieces", "others", "expected"),
    [
        (_card("crest", _effect("armour"), _effect("focus"), gems=["ruby"]), [GEM_CREST], [WORN], [("wear", "effect", "armour"), ("wear", "gem", "ruby")]),
        (_card("hood", _effect("health"), _effect("armour"), _effect("focus")), [CREST], [WORN], [("wear", "effect", "health"), ("wear", "effect", "armour")]),
        (_card("mitts", _effect("focus"), _effect("health"), slot="gloves"), [CREST], [OWN_CREST], [("donor", "effect", "health")]),
        (_wand(), [GEM_CREST], [WORN], [("gem", "gem", "ruby")]),
        (_ruby(), [WEAPON], [WORN], []),
        (_card("hat", _effect("focus")), [CREST], [WORN], []),
        (_card("hat", _effect("focus")), None, [WORN], []),
    ],
    ids=["build item", "until then", "donor", "gem source", "loose gem", "no use", "no build"],
)
def test_the_answer_names_the_wanted_enchantments_and_gems(card, pieces, others, expected):
    assert [(part["kind"], part["type"], part["name"]) for part in _answer(card, pieces, others)["parts"]] == expected


def test_a_switch_takes_the_wanted_parts_away():
    assert _answer(_mitts(), [CREST], [OWN_CREST], enabled=set(REASONS) - {"donor"})["parts"] == []
