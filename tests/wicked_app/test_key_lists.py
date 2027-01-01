import sys
from copy import deepcopy
from functools import partial

import pytest

from app.wicked_app.key_lists import KeyList, OpenList, build_list_content, shop_list_content


def _trade(name: str, held: int, count: int = 3) -> dict[str, object]:
    return {"key": name, "id": name, "place": "trade", "affordable": held >= count, "price": [{"name": "Bone", "held": held, "count": count}]}


SHOP_ITEM = {"key": "hat", "id": "hat", "place": "shop"}


def test_the_list_is_drawn_again_only_when_it_looks_different():
    content = shop_list_content([_trade("hand", 5), SHOP_ITEM], None, {})

    assert shop_list_content([SHOP_ITEM, _trade("hand", 50)], None, {}) == content
    assert shop_list_content([SHOP_ITEM, _trade("hand", 5), {"key": "own", "id": "own", "place": "bag"}], None, {}) == content
    assert shop_list_content([_trade("hand", 2), SHOP_ITEM], None, {}) != content
    assert shop_list_content([_trade("hand", 5)], None, {}) != content
    assert shop_list_content([_trade("hand", 5), SHOP_ITEM], {"cards": {"hat": {"detail": "For your build: helmet"}}}, {}) != content


def test_a_reward_is_in_the_list_only_when_your_build_wants_it():
    reward = {"key": "gloves", "id": "gloves", "place": "reward"}
    advice = {"cards": {"gloves": {"detail": "For your build: gloves"}}}

    assert shop_list_content([SHOP_ITEM, reward], {"cards": {}}, {}) == shop_list_content([SHOP_ITEM], {"cards": {}}, {})
    assert shop_list_content([SHOP_ITEM, reward], advice, {}) != shop_list_content([SHOP_ITEM], advice, {})


def test_trades_that_share_a_material_show_how_much_you_have():
    three, four = ([_trade("hand", held), _trade("foot", held)] for held in (3, 4))

    assert shop_list_content(three, None, {}) != shop_list_content(four, None, {})


def test_a_new_reason_changes_the_list():
    content = shop_list_content([SHOP_ITEM], None, {})

    assert shop_list_content([SHOP_ITEM], None, {"hat": [{"word": "High roll"}]}) != content


def test_another_detail_of_a_reason_changes_the_list():
    lower, higher = ({"hat": [{"word": "Higher item level", "detail": f"Level {level}. You wear Cap, level 2"}]} for level in (3, 4))

    assert shop_list_content([SHOP_ITEM], None, lower) != shop_list_content([SHOP_ITEM], None, higher)


def test_a_merchant_without_offers_changes_the_list():
    later = {"key": "boots", "id": "boots", "place": "later", "merchant": "Bob"}

    assert shop_list_content([SHOP_ITEM, later], None, {}) != shop_list_content([SHOP_ITEM], None, {})


SOLD_HAT = {"id": "hat", "name": "Hat", "image": None, "rarity": "magical", "quantity": 1, "place": "shop", "merchant": "Anna", "shopLevel": 1, "stockLevel": 1, "activity": None}
BUILD = {"name": "Storm", "traits": [{"id": "1", "name": "Conductor"}, {"id": "2", "name": "Insulated"}]}
CLASSES = [{"traits": [{"id": "1", "unlocked": True}, {"id": "2", "unlocked": False}]}]
ADVICE = {
    "pieces": [
        {
            "name": "Any helmet",
            "done": 1,
            "total": 4,
            "base": {"status": "done", "cardId": "cap", "note": ""},
            "effects": [
                {"label": "Health", "status": "get", "cardId": "hat", "note": "", "isNow": False, "wait": "Needs an Essence Ember."},
                {"label": "Focus", "status": "missing", "cardId": None, "note": "No donor"},
            ],
            "gems": [],
            "runes": [{"name": "Dash", "status": "have", "note": "Unlocked as Knight"}],
        }
    ],
    "cards": {"hat": {"word": "Buy", "detail": "Donor for your helmet: Health"}},
}


def _build_content(change=lambda build, advice, cards, classes: None) -> str:
    parts = deepcopy((BUILD, ADVICE, [SOLD_HAT], CLASSES))
    change(*parts)
    return build_list_content(*parts)


@pytest.mark.parametrize(
    "change",
    [
        lambda build, advice, cards, classes: advice["pieces"][0]["effects"][1].update(status="done"),
        lambda build, advice, cards, classes: advice["cards"]["hat"].update(word="Buy back"),
        lambda build, advice, cards, classes: advice["pieces"][0].update(done=2),
        lambda build, advice, cards, classes: advice["pieces"][0]["effects"][0].update(isNow=True, wait=""),
        lambda build, advice, cards, classes: cards[0].update(merchant="Bob"),
        lambda build, advice, cards, classes: build.update(name="Tank"),
        lambda build, advice, cards, classes: classes[0]["traits"][1].update(unlocked=True),
    ],
    ids=["need", "word", "count", "ember", "merchant", "build", "trait"],
)
def test_the_build_list_is_drawn_again_when_it_looks_different(change):
    assert _build_content(change) != _build_content()


@pytest.mark.parametrize(
    "change",
    [
        lambda build, advice, cards, classes: cards.append({**SOLD_HAT, "id": "boots"}),
        lambda build, advice, cards, classes: advice["pieces"][0]["effects"][1].update(note="Another reason"),
    ],
    ids=["unrelated item", "reason that is not in the list"],
)
def test_the_build_list_stays_when_it_looks_the_same(change):
    assert _build_content(change) == _build_content()


def test_without_an_active_build_the_list_says_so():
    assert build_list_content(None, None, [SOLD_HAT], CLASSES) != _build_content()


def _two_lists(tmp_path) -> tuple[KeyList, KeyList]:
    make_list = partial(KeyList, query="", make_key=None, taken_message="", open_list=OpenList(), read_content=str, is_on=True, address="", work_dir=tmp_path)
    return make_list(name="shop list"), make_list(name="build list")


def test_opening_one_list_closes_the_other_and_the_same_key_closes_it(tmp_path):
    shop_list, build_list = _two_lists(tmp_path)

    shop_list.follow_key(True, True)
    assert (shop_list.is_asked, build_list.is_asked) == (True, False)
    build_list.follow_key(True, True)
    assert (shop_list.is_asked, build_list.is_asked) == (False, True)
    shop_list.follow_key(False, True)
    assert build_list.is_asked
    build_list.follow_key(True, True)
    assert (shop_list.is_asked, build_list.is_asked) == (False, False)


def test_leaving_the_game_closes_the_list_and_a_list_that_is_off_closes_only_itself(tmp_path):
    shop_list, build_list = _two_lists(tmp_path)
    build_list.follow_key(True, True)

    shop_list.follow_key(False, False)
    assert build_list.is_asked
    build_list.follow_key(False, False)
    assert not build_list.is_asked
    build_list.follow_key(True, False)
    assert not build_list.is_asked


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_a_list_is_drawn_again_only_for_new_content_or_a_new_game_size(tmp_path, monkeypatch):
    from app.wicked_app import overlay

    drawn, height = [], 1080
    monkeypatch.setattr(overlay, "find_game", lambda: 1)
    monkeypatch.setattr(overlay, "window_rect", lambda window: (0, 0, 1920, height))
    monkeypatch.setattr(overlay, "draw_card", lambda address, work_dir, scale: drawn.append(scale))
    shop_list, _build_list = _two_lists(tmp_path)

    shop_list.draw_if_changed()
    shop_list.draw_if_changed()
    assert drawn == [1]
    height = 2160
    shop_list.draw_if_changed()
    assert drawn == [1, 2]


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_a_new_picture_keeps_the_message_about_a_taken_key(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.wicked_app import overlay

    key = SimpleNamespace(listen=lambda is_wanted: None, is_taken=True, was_pressed=lambda: False)
    taken = KeyList(name="build list", query="", make_key=lambda overlay: key, taken_message="Another program uses F8.", open_list=OpenList(), read_content=str, is_on=True, address="", work_dir=tmp_path)
    monkeypatch.setattr(overlay, "is_game_in_front", lambda: False)
    monkeypatch.setattr(overlay, "wait_for_key", lambda seconds: taken.stop())
    monkeypatch.setattr(overlay, "find_game", lambda: 1)
    monkeypatch.setattr(overlay, "window_rect", lambda window: (0, 0, 1920, 1080))
    monkeypatch.setattr(overlay, "draw_card", lambda address, work_dir, scale: "picture")

    taken._show_loop()
    taken.draw_if_changed()

    assert taken.error == "Another program uses F8."
