import pytest

from app.wicked_app.builds import build_advice
from app.wicked_app.item_sources import ItemSources
from tests.wicked_app.test_answers import _card, _effect, _piece


CREST, RUBY = "item:crest", {"id": "item:ruby", "name": "ruby"}
ROW = {"place": "", "level": None, "last_level": None, "rarities": 15, "price": None}
SHOP = {**ROW, "kind": "shop", "place": "Mira", "level": 4}
TRADE = {**ROW, "kind": "trade", "place": "Finley", "price": [{"item": "item:tooth", "name": "Tooth", "count": 1}]}
LOOT = {**ROW, "kind": "loot", "level": 8}
CHEST = {**ROW, "kind": "place", "place": "In a royal chest in the Black Trench"}


def _advice(pieces, cards, rows=None, classes=(), **build):
    return build_advice({"pieces": pieces, **build}, cards, list(classes), None, ItemSources(rows, cards))


def _steps(*arguments, **options):
    return [(step["action"], step["name"], step["where"]) for step in _advice(*arguments, **options)["steps"]]


def _crest(**changes):
    return _piece("helmet", catalogueId=CREST, name="crest", **{"rarity": "any", **changes})


def _mage(points, **unlocks):
    entry = {"id": "1", "name": "Focus Mind", "cost": 100, "unlocked": False}
    return {"number": 7, "name": "Mage", "points": points, "traits": [], "runes": [], **{kind: [entry] for kind in unlocks}}


@pytest.mark.parametrize(
    ("card", "step"),
    [
        (_card("crest"), ("Wear", "crest", "It is in your bag.")),
        (_card("crest", place="shop"), ("Buy", "crest", "Mira sells it now.")),
        (_card("crest", place="sold"), ("Buy back", "crest", "You sold it.")),
        (_card("crest", place="later"), ("Get shop level 3", "crest", "Mira sells it at shop level 3. The shop is level 2.")),
    ],
)
def test_a_step_says_what_to_do_with_the_item(card, step):
    assert _steps([_crest()], [card]) == [step]


def test_a_worn_item_and_an_item_above_your_level_are_no_step():
    assert _steps([_crest()], [_card("crest", place="equipped")]) == []
    assert _steps([_crest()], [_card("crest", heroLevel=5, requiredLevel=8)]) == []


def test_a_trade_says_what_is_missing_and_where_that_is():
    rows = {CREST: [TRADE], "item:tooth": [{**ROW, "kind": "place", "place": "Falstead Darak in the Black Trench can drop it"}]}

    assert _steps([_crest()], [], rows) == [("Trade", "crest", "Finley trades it for 1 Tooth. You have 0. Tooth: Falstead Darak in the Black Trench can drop it.")]
    tooth = _card("tooth", slot=None, gear=False)
    assert _steps([_crest()], [tooth], rows) == [("Trade", "crest", "Finley trades it for 1 Tooth. You have 1. Your save does not show this trade yet.")]


def test_a_trade_says_where_the_merchant_is():
    place = "Last save: Finley is in the Black Trench."
    tooth = _card("tooth", slot=None, gear=False)
    advice = build_advice({"pieces": [_crest()]}, [tooth], [], None, ItemSources({CREST: [TRADE]}, [tooth], {"Finley": place}))
    for_trade = _card("crest", place="trade", affordable=True, merchant="Finley", merchantPlace=place, price=[{"name": "Tooth", "count": 1, "held": 1}])

    assert advice["steps"][0]["where"] == f"Finley trades it for 1 Tooth. You have 1. {place} Your save does not show this trade yet."
    assert advice["pieces"][0]["base"]["note"] == f"Finley trades it for 1 Tooth. You have 1. {place}"
    assert _steps([_crest()], [for_trade]) == [("Trade", "crest", f"Finley trades it for 1 Tooth. You have 1. {place}")]


def test_what_you_can_do_now_comes_first_and_there_are_three_steps():
    pieces = [_crest(), _piece("gloves", catalogueId="item:mitts", name="mitts", rarity="any"), _piece("ring", catalogueId="item:band", name="band", rarity="any")]
    cards = [_card("mitts", slot="gloves", place="shop"), _card("other", place="shop")]
    rows = {CREST: [SHOP], "item:band": [CHEST]}

    steps = _steps(pieces, cards, rows, [_mage(20, traits=True)], traits=[{"id": "1", "name": "Focus Mind"}])

    assert [step[:2] for step in steps] == [("Buy", "mitts"), ("Find", "band"), ("Get shop level 4", "crest")]


@pytest.mark.parametrize(("points", "action", "weapon"), [(100, "Unlock", ""), (99, "Earn points", " No weapon known.")])
def test_a_trait_is_a_step_when_it_is_locked(points, action, weapon):
    steps = _steps([], [], {}, [_mage(points, traits=True)], traits=[{"id": "1", "name": "Focus Mind"}])

    assert steps == [(action, "Focus Mind", f"Mage class trait, 100 points. You have {points}.{weapon}")]


def test_random_loot_is_a_step_only_without_something_better():
    pieces = [_crest(), _piece("ring", catalogueId="item:band", name="band", rarity="any")]

    assert _steps(pieces, [], {CREST: [LOOT]}) == [("Look for", "crest", "Random loot, item level 8 and up.")]
    assert _steps(pieces, [], {CREST: [LOOT], "item:band": [CHEST]}) == [("Find", "band", "In a royal chest in the Black Trench.")]


def test_a_gem_has_no_step_without_a_place_for_it():
    ruby = _card("ruby", slot=None, gear=False)

    assert _steps([_crest(gems=[RUBY])], [ruby]) == []
    assert _steps([_crest(gems=[RUBY])], [ruby, _card("crest", place="equipped")]) == []
    assert [step[0] for step in _steps([_crest(gems=[RUBY])], [ruby, _card("crest", place="equipped", gemSlots=1)])] == ["Put in"]


def test_a_gem_for_a_full_slot_says_what_has_to_come_out():
    worn = _card("crest", place="equipped", gemSlots=1, gems=["opal"])

    [step] = _steps([_crest(gems=[RUBY])], [_card("ruby", slot=None, gear=False), worn])

    assert step == ("Put in", "ruby", "You have it. Eleanor puts it in. opal is in the slot now. At Eleanor choose Destroy, never Extract. Extract destroys the item.")


def test_the_wrong_rarity_is_no_step():
    advice = _advice([_crest(rarity="legendary")], [_card("crest", place="shop")], {CREST: [{**SHOP, "rarities": 1}]})

    assert advice["steps"] == []


def test_the_best_item_to_wear_until_then_is_there_once_per_piece():
    hats = [_card(name, _effect("health"), place=place) for name, place in (("cap", "shop"), ("hood", "bag"), ("veil", "later"))]

    advice = _advice([_crest(effects=[{"key": "health", "label": "Health"}])], hats)

    assert [(item["cardId"], item["status"], item["piece"]) for item in advice["wearNow"]] == [("hood", "have", "crest")]


def test_an_item_above_your_level_waits():
    hat = _card("hood", _effect("health"), heroLevel=5, requiredLevel=8)

    advice = _advice([_crest(effects=[{"key": "health", "label": "Health"}])], [hat])

    assert advice["wearNow"] == []
    assert (advice["cards"]["hood"]["word"], advice["cards"]["hood"]["note"]) == ("Keep", "Your level is 5. You can wear it at level 8.")


def test_a_step_has_the_mark_of_its_item():
    worn = _card("crest", place="equipped", gemSlots=1)
    ruby, hat = _card("ruby", slot=None, gear=False), _card("hat", gems=["ruby"], gemSlots=1)
    focus, ember = {"key": "focus", "label": "Focus"}, _card("Essence Ember", slot=None, gear=False)
    cases = [
        ([_crest()], [_card("crest")]),
        ([_crest(gems=[RUBY])], [worn, ruby]),
        ([_crest(gems=[RUBY])], [worn, hat]),
        ([_crest(effects=[focus])], [_card("crest", _effect("armour"), place="equipped"), _card("mitts", _effect("focus"), slot="gloves"), ember]),
    ]

    assert [[step["mark"] for step in _advice(*case)["steps"]] for case in cases] == [["wear"], ["part"], ["gem"], ["donor"]]
