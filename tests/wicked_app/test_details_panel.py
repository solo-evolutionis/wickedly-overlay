import pytest

from app.wicked_app.details_panel import panel_marks


STAGGER = {"key": "stagger", "text": "Stagger Damage increased by 12%", "readable": True}
BACKSTAB = {"key": "backstab", "text": "Damage increased by 22% for 30 seconds after Backstab", "readable": True}
SPEAR = {"key": "spear", "name": "Assegai", "place": "bag", "effects": [STAGGER, BACKSTAB], "gems": ["Ruby"], "gemEffects": ["Critical Damage increased by X"]}


def _answer(*parts):
    return {"parts": [{"kind": kind, "type": part_type, "name": name} for kind, part_type, name in parts]}


WANTED = {"spear": _answer(("wear", "effect", "backstab"))}


def _panel(name="Assegai", gems="Gems 1/1", title="Enchantments 2/3", gem="Critical Damage increased by 20%", first="Stagger Damage increased by 12%", second="Damage increased by 22% for 30 seconds", third="after Backstab", name_left=15, name_top=41):
    texts = [(gems, 15, 300), (gem, 60, 330), (title, 92, 378), (first, 55, 403), (second, 55, 427), (third, 38, 451), ("The men of Arvos use these spears", 15, 484)]
    return [(name, name_left, name_top, 20), *((text, left, top, 18) for text, left, top in texts if text)]


def _marks(lines, cards=(SPEAR,), answers=WANTED):
    return [(mark.kind, mark.top, mark.lines) for mark in panel_marks(lines, cards, answers)]


def test_the_mark_is_at_the_wanted_enchantment_with_all_its_lines():
    assert _marks(_panel()) == [("wear", 424, 2)]


@pytest.mark.parametrize(
    ("part", "top"),
    [(("donor", "effect", "stagger"), 400), (("gem", "gem", "Ruby"), 327), (("wear", "gem", "Ruby"), 327)],
)
def test_a_donor_and_a_gem_get_their_own_sign(part, top):
    assert _marks(_panel(), answers={"spear": _answer(part)}) == [(part[0], top, 1)]


def test_each_wanted_line_gets_a_mark():
    answer = _answer(("wear", "effect", "backstab"), ("wear", "gem", "Ruby"))

    assert _marks(_panel(), answers={"spear": answer}) == [("wear", 327, 1), ("wear", 424, 2)]


def test_a_letter_that_is_read_wrong_does_no_harm():
    assert _marks(_panel(name="ASSEGAI", first="x Stagqer Damage increased by 12%")) == [("wear", 424, 2)]


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "Grasping Magus Wand"},
        {"name_left": 390},  # two items next to each other
        {"name_top": 65},  # the panel is moving
        {"second": "Damage increased by 21% for 30 seconds"},
        {"second": "Fire increased by 22% for 30 seconds"},
        {"third": ""},
        {"first": ""},
        {"first": "Damage increased by 22% for 30 seconds after Backstab"},
        {"gem": ""},
        {"title": "Enchantments 3/3"},
        {"gems": "Gems 0/1"},
    ],
    ids=["other name", "other place", "moving", "other number", "other word", "half a line", "missing enchantment", "twice the same line", "missing gem", "more enchantments", "no gem"],
)
def test_a_panel_that_is_not_surely_this_item_gets_no_mark(changes):
    assert _marks(_panel(**changes)) == []


def test_an_enchantment_or_gem_that_the_app_does_not_know_gives_no_mark():
    assert _marks(_panel(), [{**SPEAR, "effects": [{**STAGGER, "readable": False}, BACKSTAB]}]) == []
    assert _marks(_panel(), [{**SPEAR, "gemEffects": [None]}]) == []


def test_two_items_with_the_same_text_get_a_mark_only_with_the_same_answer():
    twin = {**SPEAR, "key": "twin", "place": "stash"}

    assert _marks(_panel(), [SPEAR, twin], {**WANTED, "twin": WANTED["spear"]}) == [("wear", 424, 2)]
    assert _marks(_panel(), [SPEAR, twin], {**WANTED, "twin": _answer()}) == []


def test_the_numbers_tell_two_items_with_one_name_apart():
    weaker = {**SPEAR, "key": "weaker", "effects": [{**STAGGER, "text": "Stagger Damage increased by 9%"}, BACKSTAB]}

    assert _marks(_panel(), [weaker, SPEAR], {**WANTED, "weaker": _answer()}) == [("wear", 424, 2)]
    assert _marks(_panel(first="Stagger Damage increased by 9%"), [weaker, SPEAR], {**WANTED, "weaker": _answer()}) == []


def test_a_worn_item_gets_no_mark_and_neither_does_its_twin():
    worn = {**SPEAR, "key": "worn", "place": "equipped"}

    assert _marks(_panel(), [worn], {"worn": WANTED["spear"]}) == []
    assert _marks(_panel(), [worn, SPEAR], {**WANTED, "worn": WANTED["spear"]}) == []
