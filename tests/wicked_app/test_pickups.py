import threading

import pytest
from fastapi.testclient import TestClient

from app.wicked_app import pickups
from app.wicked_app.api import create_app
from app.wicked_app.highlights import item_answers
from app.wicked_app.pickups import PickupOverlay, Pickups
from app.wicked_app.settings import AppSettings


ENABLED = {"build", "legendary", "high", "enchanted"}


def _card(key: str, **changes) -> dict[str, object]:
    card = {"key": key, "id": f"id-{key}", "newAt": 100.0, "place": "bag", "slot": "helmet", "rarity": "magical", "level": 3, "exalted": False, "type": "Helmet", "gear": True, "owned": 1, "rollWord": "", "effects": [{"key": "health", "readable": True, "fixed": False, "word": "Low"}]}
    return {**card, **changes}


def _find(pickups: Pickups, cards, advice=None, enabled: set[str] = ENABLED) -> tuple[list[str], list[str]]:
    return pickups.find(cards, item_answers(cards, advice, enabled))


def _found(new_card: dict[str, object], advice: dict[str, object] | None = None, enabled: set[str] = ENABLED) -> list[str]:
    pickups = Pickups()
    _find(pickups, [], advice, enabled)
    useful, _others = _find(pickups, [new_card], advice, enabled)
    return useful


def _shown_address(monkeypatch, tmp_path, useful, others) -> tuple[str, float]:
    shown = []
    monkeypatch.setattr("app.wicked_app.overlay.is_game_in_front", lambda: True)
    monkeypatch.setattr("app.wicked_app.overlay.show_over_game", lambda address, work_dir, seconds: shown.append((address, seconds)))
    PickupOverlay(find_pickups=lambda: ([], []), address="", work_dir=tmp_path)._show(useful, others)
    [found] = shown
    return found


def test_items_from_before_the_start_get_no_card():
    pickups = Pickups()

    assert _find(pickups, [_card("old")]) == ([], [])
    assert _find(pickups, [_card("old"), _card("fresh")]) == (["fresh"], [])
    assert _find(pickups, [_card("old"), _card("fresh")]) == ([], [])


def test_every_new_item_of_one_save_is_found():
    pickups = Pickups()
    _find(pickups, [_card("wood", slot=None, effects=[], newAt=1.0)])
    wood = _card("wood", slot=None, effects=[], newAt=2.0)
    plain = _card("plain", effects=[])

    assert _find(pickups, [wood, _card("hat"), plain, _card("boots")]) == (["hat", "boots"], ["plain", "wood"])
    assert _find(pickups, [wood, _card("hat"), plain, _card("boots")]) == ([], [])


def test_a_stack_that_grows_gets_no_second_card():
    pickups = Pickups()
    advice = {"cards": {"id-gem": {"kind": "part", "word": "Keep", "detail": "", "note": ""}}, "total": 1}
    _find(pickups, [], advice)

    assert _find(pickups, [_card("gem", slot=None, effects=[], newAt=1.0)], advice) == (["gem"], [])
    assert _find(pickups, [_card("gem", slot=None, effects=[], newAt=2.0)], advice) == ([], ["gem"])


@pytest.mark.parametrize(
    ("useful", "others", "address", "seconds"),
    [
        (["hat"], [], "/overlay?card=hat&more=0", 8),
        (["hat"], ["plain", "wood"], "/overlay?card=hat&row=plain&row=wood&more=0", 10),
        (["a", "b", "c", "d"], ["e"], "/overlay?card=a&card=b&card=c&row=d&row=e&more=0", 16),
        (["a"], list("bcdefghi"), "/overlay?card=a&row=b&row=c&row=d&row=e&row=f&row=g&more=2", 14),
        ([], [], "/overlay?more=0", 8),
    ],
    ids=["one item", "one useful item of three", "more than three useful items", "more items than rows", "example"],
)
def test_the_pop_up_has_every_new_item(tmp_path, monkeypatch, useful, others, address, seconds):
    assert _shown_address(monkeypatch, tmp_path, useful, others) == (address, seconds)


def test_new_items_without_a_reason_show_nothing(tmp_path, monkeypatch):
    shown, is_done = [], threading.Event()
    overlay = PickupOverlay(find_pickups=lambda: ([], ["plain"]), address="", work_dir=tmp_path)
    monkeypatch.setattr(overlay, "_show", lambda useful, others: (shown.append((useful, others)), is_done.set()))
    overlay.start()
    overlay.save_was_read()
    overlay.show_example()

    assert is_done.wait(5)
    overlay.stop()
    assert shown == [([], [])]


def test_an_old_pickup_gets_no_card_when_the_build_changes():
    pickups = Pickups()
    _find(pickups, [], {"cards": {}, "total": 1}, {"donor"})
    assert _find(pickups, [_card("hat")], {"cards": {}, "total": 1}, {"donor"}) == ([], ["hat"])
    assert _find(pickups, [_card("hat")], {"cards": {"id-hat": {"kind": "donor", "word": "Donor", "detail": "", "note": ""}}, "total": 1}, {"donor"}) == ([], [])


@pytest.mark.parametrize("changes", [{"effects": []}, {"slot": None}, {"place": "shop"}, {"newAt": None}])
def test_only_your_new_enchanted_gear_gets_a_card(changes):
    assert _found(_card("hat")) == ["hat"]
    assert _found(_card("hat", **changes)) == []


def test_an_item_without_a_reason_that_is_on_gets_no_card():
    enabled = ENABLED - {"enchanted"}

    assert _found(_card("hat"), enabled=enabled) == []
    assert _found(_card("hat", effects=[{"key": "health", "readable": True, "fixed": False, "word": "High"}]), enabled=enabled) == ["hat"]
    assert _found(_card("hat", rarity="legendary"), enabled=enabled) == ["hat"]
    assert _found(_card("gem", slot=None, effects=[]), {"cards": {"id-gem": {"kind": "part", "word": "Keep", "detail": "", "note": ""}}, "total": 1}, enabled) == ["gem"]


def test_the_reasons_can_be_switched_and_stay_so(tmp_path):
    settings = AppSettings(data_root=tmp_path, game_install=tmp_path / "game", save_root=None)
    client = TestClient(create_app(settings))
    on = {entry["option"]: entry["on"] for entry in client.get("/api/status").json()["overlay"]["highlights"]}
    assert (on["highlight-perfect"], on["highlight-enchanted"]) == (True, False)

    client.post("/api/overlay", json={"option": "highlight-perfect", "on": False})
    client.post("/api/overlay", json={"option": "highlight-enchanted", "on": True})

    overlay = TestClient(create_app(settings)).get("/api/status").json()["overlay"]
    on = {entry["option"]: entry["on"] for entry in overlay["highlights"]}
    assert (on["highlight-perfect"], on["highlight-enchanted"]) == (False, True)


def test_the_highlights_in_the_shop_can_be_switched_and_stay_so(tmp_path):
    settings = AppSettings(data_root=tmp_path, game_install=tmp_path / "game", save_root=None)
    client = TestClient(create_app(settings))
    assert client.get("/api/status").json()["overlay"]["shopHighlights"] == {"on": True, "error": ""}

    assert client.post("/api/overlay", json={"option": "shop-highlights", "on": False}).json()["shopHighlights"]["on"] is False
    assert TestClient(create_app(settings)).get("/api/status").json()["overlay"]["shopHighlights"]["on"] is False


def test_the_build_list_can_be_switched_and_stays_so(tmp_path):
    settings = AppSettings(data_root=tmp_path, game_install=tmp_path / "game", save_root=None)
    client = TestClient(create_app(settings))
    assert client.get("/api/status").json()["overlay"]["buildList"] == {"on": True, "error": ""}

    overlay = client.post("/api/overlay", json={"option": "build-list", "on": False}).json()
    assert (overlay["buildList"]["on"], overlay["shopList"]["on"]) == (False, True)
    assert TestClient(create_app(settings)).get("/api/status").json()["overlay"]["buildList"]["on"] is False


def test_a_card_that_fails_does_not_stop_the_next_one(tmp_path, monkeypatch):
    shown, is_done = [], threading.Event()

    def show(useful, others):
        shown.append(useful)
        if len(shown) == 1:
            overlay.save_was_read()
            raise RuntimeError("no Edge")
        is_done.set()

    overlay = PickupOverlay(find_pickups=lambda: (["hat"], []), address="", work_dir=tmp_path)
    monkeypatch.setattr(overlay, "_show", show)
    overlay.start()
    overlay.save_was_read()

    assert is_done.wait(5)
    overlay.stop()
    assert "no Edge" in overlay.error


def test_the_cards_can_be_turned_off_and_stay_off(tmp_path, monkeypatch):
    monkeypatch.setattr(pickups.PickupOverlay, "start", lambda self: None)
    settings = AppSettings(data_root=tmp_path, game_install=tmp_path / "game", save_root=None)
    client = TestClient(create_app(settings))
    assert client.get("/api/status").json()["overlay"]["pickupCards"]["on"] is True

    client.post("/api/overlay", json={"option": "pickup-cards", "on": False})

    overlay = TestClient(create_app(settings)).get("/api/status").json()["overlay"]
    assert {name: overlay[name] for name in ("possible", "pickupCards", "shopList", "buildList", "itemCard")} == {
        "possible": False,
        "pickupCards": {"on": False, "error": ""},
        "itemCard": {"on": True, "error": ""},
        "shopList": {"on": True, "error": ""},
        "buildList": {"on": True, "error": ""},
    }
    assert client.post("/api/overlay/example").status_code == 409
