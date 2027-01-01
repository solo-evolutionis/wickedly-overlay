import pytest

from app.wicked_app.highlights import REASONS, highlight_reasons, is_better


def _effect(key: str, score: int | None = 30, **changes) -> dict[str, object]:
    return {"key": key, "text": f"{key} {score}", "score": score, "range": "5%-15%", "readable": True, "fixed": False, "bad": False, "word": "Low", **changes}


def _card(key: str, *effects, **changes) -> dict[str, object]:
    card = {"key": key, "id": f"id-{key}", "name": key.title(), "slot": "helmet", "type": "Helmet", "rarity": "magical", "level": 3, "exalted": False}
    return {**card, "effects": list(effects), **changes}


def _names(card, worn=(), advice=None, enabled=frozenset(REASONS)) -> list[str]:
    return [reason["name"] for reason in highlight_reasons(card, worn, advice, set(enabled))]


@pytest.mark.parametrize(
    ("card", "advice", "name"),
    [
        (_card("hat", _effect("health")), {"cards": {"id-hat": {"word": "Keep", "detail": "For your build: helmet"}}}, "build"),
        (_card("hat", _effect("health")), {"cards": {"id-hat": {"word": "Donor", "detail": "Donor for your ring"}}}, "donor"),
        (_card("hat", _effect("health", word="Perfect")), None, "perfect"),
        (_card("hat", _effect("health", word="Level best")), None, "level-best"),
        (_card("hat", _effect("health"), rarity="legendary"), None, "legendary"),
        (_card("hat", _effect("health", word="High")), None, "high"),
        (_card("hat", _effect("health")), None, "enchanted"),
    ],
)
def test_each_reason_has_its_own_switch(card, advice, name):
    assert name in _names(card, advice=advice)
    assert name not in _names(card, advice=advice, enabled=set(REASONS) - {name})


def test_items_without_a_reason_get_none():
    assert _names(_card("stone", slot=None)) == []
    assert _names(_card("axe", _effect("wood", word="Perfect"), slot=None)) == []


def test_only_the_highest_word_for_the_same_rolls_is_shown():
    card = _card("hat", _effect("health", word="Perfect"))

    assert _names(card) == ["perfect"]
    assert _names(card, enabled={"level-best", "high"}) == ["level-best"]
    assert _names(card, enabled={"high"}) == ["high"]


def test_the_special_look_needs_every_roll():
    whole = _card("hat", _effect("health", word="Level best"), _effect("charm", word=None, fixed=True))
    half = _card("hat", _effect("health", word="Level best"), _effect("focus", word="Low"))

    [reason] = highlight_reasons(whole, [], None, {"level-best"})
    assert (reason["word"], reason["onEveryRoll"]) == ("Level best", True)
    [reason] = highlight_reasons(half, [], None, {"level-best"})
    assert (reason["word"], reason["onEveryRoll"]) == ("Level best on 1 of 2", False)


def test_better_shows_what_you_wear():
    [reason] = highlight_reasons(_card("new", _effect("health", 40)), [_card("old", _effect("health", 20))], None, {"better"})

    assert reason["word"] == "Better than your Old"
    assert "health 20" in reason["detail"]


@pytest.mark.parametrize(
    ("new", "worn", "expected"),
    [
        ([_effect("health", 30)], [_effect("health", 20)], True),
        ([_effect("health", 20)], [_effect("health", 20)], False),
        ([_effect("health", 20), _effect("focus")], [_effect("health", 20)], True),
        ([_effect("health", 10), _effect("focus")], [_effect("health", 20)], False),
        ([_effect("focus", 90)], [_effect("health", 20)], False),
        ([_effect("health", 20), _effect("lose focus", bad=True)], [_effect("health", 20)], False),
        ([_effect("health", 30)], [_effect("health", None)], False),
        ([_effect("health", 30, range="1%-9%")], [_effect("health", 20)], False),
        ([_effect("health", 30)], [_effect("health", 20), _effect("unknown", readable=False)], False),
        ([_effect("health", 30)], [], True),
    ],
)
def test_better_needs_every_worn_enchantment_and_one_gain(new, worn, expected):
    assert is_better(_card("new", *new), _card("old", *worn)) is expected


def test_better_compares_the_same_kind_of_item_only():
    new = _card("new", _effect("health", 30), slot="weapon", type="Sword")

    assert is_better(new, _card("old", slot="weapon", type="Sword")) is True
    assert is_better(new, _card("old", slot="weapon", type="Wand")) is False
    assert is_better(new, _card("old", slot="helmet")) is False
    assert is_better(new, _card("old", slot="weapon", type="Sword", exalted=True)) is False
    assert is_better(new, {**new}) is False


def test_a_higher_item_level_counts_for_the_same_kind_without_enchantments():
    worn = [_card("old", level=5), _card("club", slot="weapon", type="Club", level=5)]

    [reason] = highlight_reasons(_card("new", level=6), worn, None, set(REASONS))
    assert (reason["name"], reason["word"], reason["detail"]) == ("higher-level", "Higher item level", "Level 6. You wear Old, level 5")
    assert _names(_card("new", level=5), worn) == []
    assert _names(_card("sword", slot="weapon", type="Sword", level=6), worn) == []
    assert _names(_card("clay", slot=None, level=6), [_card("odd", slot=None, level=1)]) == []
    assert _names(_card("new", level=6), worn, enabled=set(REASONS) - {"higher-level"}) == []


def test_a_ring_is_compared_with_each_worn_ring():
    rings = [_card(name, _effect("health", score), slot="ring") for name, score in (("good", 50), ("weak", 10))]

    assert "better" in _names(_card("new", _effect("health", 30), slot="ring"), rings)
    assert "better" not in _names(_card("new", _effect("health", 5), slot="ring"), rings)
