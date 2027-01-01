import sys
from copy import deepcopy
from functools import partial

import pytest

from app.wicked_app.key_lists import KeyList, ListSteps, build_list_content, shop_list_content
from app.wicked_app.places import CARD, LIST_SECONDS, LISTS, PlaceOwners


def _trade(name: str, held: int, count: int = 3) -> dict[str, object]:
    return {"key": name, "id": name, "place": "trade", "affordable": held >= count, "price": [{"name": "Bone", "held": held, "count": count}]}


SHOP_ITEM = {"key": "hat", "id": "hat", "place": "shop"}


def _answers(**reasons) -> dict[str, dict[str, object]]:
    return {key: {"reasons": reasons.get(key, [])} for key in ("hand", "foot", "hat", "own", "gloves", "boots")}


def _shop_content(cards, **reasons) -> str:
    return shop_list_content(cards, _answers(**reasons), True)


def test_the_list_is_drawn_again_only_when_it_looks_different():
    content = _shop_content([_trade("hand", 5), SHOP_ITEM])

    assert _shop_content([SHOP_ITEM, _trade("hand", 50)]) == content
    assert _shop_content([SHOP_ITEM, _trade("hand", 5), {"key": "own", "id": "own", "place": "bag"}]) == content
    assert _shop_content([_trade("hand", 2), SHOP_ITEM]) != content
    assert _shop_content([_trade("hand", 5)]) != content
    assert shop_list_content([_trade("hand", 5), SHOP_ITEM], _answers(), False) != content


def test_a_reward_is_in_the_list_only_when_your_build_wants_it_and_that_reason_is_on():
    reward = {"key": "gloves", "id": "gloves", "place": "reward"}

    assert _shop_content([SHOP_ITEM, reward]) == _shop_content([SHOP_ITEM])
    assert _shop_content([SHOP_ITEM, reward], gloves=[{"name": "high"}]) == _shop_content([SHOP_ITEM])
    assert _shop_content([SHOP_ITEM, reward], gloves=[{"name": "donor"}]) != _shop_content([SHOP_ITEM])


def test_trades_that_share_a_material_show_how_much_you_have():
    three, four = ([_trade("hand", held), _trade("foot", held)] for held in (3, 4))

    assert _shop_content(three) != _shop_content(four)


def test_another_answer_changes_the_list():
    lower, higher = ([{"name": "higher-level", "detail": f"Level {level}. You wear Cap, level 2"}] for level in (3, 4))

    assert _shop_content([SHOP_ITEM], hat=lower) != _shop_content([SHOP_ITEM])
    assert _shop_content([SHOP_ITEM], hat=lower) != _shop_content([SHOP_ITEM], hat=higher)


def test_a_merchant_without_offers_changes_the_list():
    later = {"key": "boots", "id": "boots", "place": "later", "merchant": "Bob"}

    assert _shop_content([SHOP_ITEM, later]) != _shop_content([SHOP_ITEM])


SOLD_HAT = {"id": "hat", "key": "hat", "name": "Hat", "image": None, "rarity": "magical", "quantity": 1, "place": "shop", "merchant": "Anna", "shopLevel": 1, "stockLevel": 1, "activity": None}
BUILD = {"name": "Storm", "traits": [{"id": "1", "name": "Conductor"}, {"id": "2", "name": "Insulated"}]}
CLASSES = [{"traits": [{"id": "1", "unlocked": True}, {"id": "2", "unlocked": False}]}]
ADVICE = {
    "steps": [{"action": "Buy", "name": "Hat", "where": "Anna sells it now.", "piece": "Any helmet", "cardId": "hat"}],
    "wearNow": [],
    "traitWeapons": [{"traits": ["Insulated"], "points": 10, "cost": 100, "weapon": {"name": "Pike"}}],
    "pieces": [
        {
            "name": "Any helmet",
            "image": None,
            "rarity": "magical",
            "gemSlots": 1,
            "makeRoom": "",
            "done": 1,
            "total": 4,
            "base": {"status": "done", "cardId": "hat", "note": ""},
            "effects": [
                {"label": "Health", "status": "get", "cardId": "hat", "note": "", "isNow": False},
                {"label": "Focus", "status": "missing", "cardId": None, "note": "No donor"},
            ],
            "gems": [],
            "wear": [],
            "runes": [{"name": "Dash", "status": "have", "note": "Unlocked as Knight"}],
        }
    ],
}
ANSWERS = {"hat": {"word": "Buy", "detail": "Donor for your helmet: Health", "note": "Needs an Essence Ember."}}


def _build_content(change=lambda build, advice, cards, classes, answers: None) -> str:
    parts = deepcopy((BUILD, ADVICE, [SOLD_HAT], CLASSES, ANSWERS))
    change(*parts)
    return build_list_content(*parts)


@pytest.mark.parametrize(
    "change",
    [
        lambda build, advice, cards, classes, answers: advice["pieces"][0]["effects"][1].update(status="done"),
        lambda build, advice, cards, classes, answers: answers["hat"].update(word="Buy back"),
        lambda build, advice, cards, classes, answers: advice["pieces"][0].update(done=2),
        lambda build, advice, cards, classes, answers: advice["pieces"][0]["effects"][0].update(isNow=True),
        lambda build, advice, cards, classes, answers: cards[0].update(merchant="Bob"),
        lambda build, advice, cards, classes, answers: build.update(name="Tank"),
        lambda build, advice, cards, classes, answers: classes[0]["traits"][1].update(unlocked=True),
        lambda build, advice, cards, classes, answers: advice["steps"][0].update(where="Bob sells it now."),
        lambda build, advice, cards, classes, answers: advice["wearNow"].append({"cardId": "hat", "note": "Wear it"}),
        lambda build, advice, cards, classes, answers: advice["pieces"][0]["base"].update(status="missing", note="Source not known."),
        lambda build, advice, cards, classes, answers: advice["pieces"][0].update(gemSlots=2),
        lambda build, advice, cards, classes, answers: advice["pieces"][0].update(makeRoom="Ruby is in the slot now."),
        lambda build, advice, cards, classes, answers: advice["traitWeapons"][0].update(points=20),
    ],
    ids=["need", "word", "count", "ember", "merchant", "build", "trait", "step", "wear", "source", "slots", "full slot", "points"],
)
def test_the_build_list_is_drawn_again_when_it_looks_different(change):
    assert _build_content(change) != _build_content()


@pytest.mark.parametrize(
    "change",
    [
        lambda build, advice, cards, classes, answers: cards.append({**SOLD_HAT, "id": "boots"}),
        lambda build, advice, cards, classes, answers: advice["pieces"][0]["effects"][1].update(note="Another reason"),
    ],
    ids=["unrelated item", "reason that is not in the list"],
)
def test_the_build_list_stays_when_it_looks_the_same(change):
    assert _build_content(change) == _build_content()


def test_without_an_active_build_the_list_says_so():
    assert build_list_content(None, None, [SOLD_HAT], CLASSES, ANSWERS) != _build_content()


def _two_lists(tmp_path) -> tuple[KeyList, KeyList]:
    make_list = partial(KeyList, query="", make_key=None, taken_message="", owners=PlaceOwners(), read_content=str, is_on=True, address="", work_dir=tmp_path)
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


def test_both_sticks_step_through_the_lists_that_are_on(tmp_path):
    shop_list, build_list = lists = _two_lists(tmp_path)
    steps = ListSteps(lists)

    def step():
        steps.step()
        return shop_list.is_asked, build_list.is_asked

    assert [step() for _ in range(4)] == [(True, False), (False, True), (False, False), (True, False)]
    shop_list.close()
    shop_list.is_on = False
    assert [step() for _ in range(3)] == [(False, True), (False, False), (False, True)]
    build_list.close()
    build_list.is_on = False
    assert step() == (False, False)


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_an_open_list_moves_to_the_right_in_a_shop_and_closes_by_itself_in_the_world(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from PIL import Image

    from app.wicked_app import overlay

    clock, moments, places = [0.0], [], []
    window = SimpleNamespace(prepare=lambda picture, left, top: places.append((left, top)), show_again=lambda: places.append("shown"), hide=lambda: places.append("hidden"), close=lambda: None)
    key = SimpleNamespace(listen=lambda is_wanted: None, is_taken=False, was_pressed=lambda: len(moments) == 1)
    owners = PlaceOwners(lambda: clock[0])
    shop_list = KeyList(name="shop list", query="", make_key=lambda overlay: key, taken_message="", owners=owners, read_content=str, is_on=True, address="", work_dir=tmp_path)
    shop_list._picture = Image.new("RGBA", (432, 500))

    def wait(_seconds):
        moments.append(None)
        if len(moments) == 2:
            owners.set_lists_place(CARD)
        if len(moments) == 3:
            owners.set_lists_place(LISTS)
        if len(moments) == 4:
            clock[0] += LIST_SECONDS
        if len(moments) == 5:
            shop_list.stop()

    monkeypatch.setattr(overlay, "OverlayWindow", lambda: window)
    monkeypatch.setattr(overlay, "is_game_in_front", lambda: True)
    monkeypatch.setattr(overlay, "find_game", lambda: 1)
    monkeypatch.setattr(overlay, "window_rect", lambda window: (0, 0, 1920, 1080))
    monkeypatch.setattr(overlay, "wait_for_key", wait)
    shop_list._show_loop()

    assert places == [(24, 250), "shown", (1464, 230), (24, 250), "hidden"]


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
    taken = KeyList(name="build list", query="", make_key=lambda overlay: key, taken_message="Another program uses F8.", owners=PlaceOwners(), read_content=str, is_on=True, address="", work_dir=tmp_path)
    monkeypatch.setattr(overlay, "is_game_in_front", lambda: False)
    monkeypatch.setattr(overlay, "wait_for_key", lambda seconds: taken.stop())
    monkeypatch.setattr(overlay, "find_game", lambda: 1)
    monkeypatch.setattr(overlay, "window_rect", lambda window: (0, 0, 1920, 1080))
    monkeypatch.setattr(overlay, "draw_card", lambda address, work_dir, scale: "picture")

    taken._show_loop()
    taken.draw_if_changed()

    assert taken.error == "Another program uses F8."
