import sys
from types import SimpleNamespace

import pytest

from app.wicked_app.item_card import ItemCard, ScreenReader, find_item, last_pickup
from app.wicked_app.places import CARD, LISTS, PlaceOwners


def _card(key: str, name: str, *effects: str, **changes) -> dict[str, object]:
    card = {"key": key, "name": name, "slot": "trousers", "place": "bag", "newAt": None}
    return {**card, "effects": [{"text": text} for text in effects], **changes}


def _found(lines, cards, pointer=(0, 0)) -> str | None:
    found = find_item([line if isinstance(line, tuple) else (line, 0, 0, 20) for line in lines], cards, pointer)
    return found and found["key"]


HAT = _card("hat", "Apprentice's Hat", "Innate Focus increased by 16%")


@pytest.mark.parametrize("line", ["Apprentice's Hat", "APPRENTICE’S HAT", "Apprentlce's Hat", "x Apprentice's Hat 3"])
def test_the_name_is_found_when_it_is_read_almost_right(line):
    assert _found(["Inventory", line], [HAT]) == "hat"


def test_other_text_finds_nothing():
    assert _found(["Inventory", "Hat", "Focus"], [HAT]) is None
    assert _found(["Clay"], [_card("clay", "Clay", slot=None)]) is None
    assert _found(["Apprentice's Hat"], [{**HAT, "place": "later"}]) is None


def test_the_enchantments_choose_between_items_with_one_name():
    cards = [
        _card("plain", "Breeches"),
        _card("low", "Breeches", "Health Regeneration increased by 50%"),
        _card("best", "Breeches", "Health Regeneration increased by 65%"),
    ]

    assert _found(["Breeches", "Health Regeneration", "increased by 65%"], cards) == "best"
    assert _found(["Breeches", "Health Regeneration increased by", "50"], cards) == "low"


def test_the_worn_item_loses_from_the_item_that_you_look_at():
    worn, new = _card("worn", "Old Braies", place="equipped"), _card("new", "Breeches")

    assert _found(["Old Braies", "Breeches"], [worn, new]) == "new"
    assert _found(["Old Braies"], [worn, new]) == "worn"


def test_the_nearest_name_wins_when_nothing_else_helps():
    cards = [_card("left", "Breeches"), _card("right", "Leather Cap")]

    assert _found([("Breeches", 10, 10, 20), ("Leather Cap", 900, 10, 20)], cards, pointer=(880, 30)) == "right"


def test_the_last_pickup_is_enchanted_gear_of_yours():
    cards = [_card("old", "A", "x", newAt=1.0), _card("new", "B", "x", newAt=2.0), _card("plain", "C", newAt=3.0), _card("shop", "D", "x", newAt=4.0, place="shop")]

    assert last_pickup(cards)["key"] == "new"
    assert last_pickup([]) is None


def test_the_open_card_follows_the_item_and_draws_each_item_once(tmp_path, monkeypatch):
    from PIL import Image

    cards = [HAT, _card("new", "Breeches", "x", newAt=2.0)]
    item_card = ItemCard(read_cards=lambda: cards, read_answers=dict, reader=ScreenReader(), owners=PlaceOwners(), is_on=True, address="", work_dir=tmp_path)
    screen, drawn = [], []
    monkeypatch.setattr(item_card._reader, "read", lambda picture: [(text, 0, 0, 20) for text in screen])
    overlay = SimpleNamespace(
        take_picture=lambda area: Image.new("RGB", (16, 9)),
        pointer_place=lambda: (0, 0),
        card_scale=lambda area: 1.0,
        draw_card=lambda address, work_dir, scale: drawn.append(address) or Image.new("RGBA", (len(drawn), 1)),
    )

    def look(*texts, is_first=False):
        screen[:] = texts
        return item_card.picture_of_item(overlay, (0, 0, 16, 9), is_first=is_first)

    look("Inventory", is_first=True)
    hat = look("Apprentice's Hat")
    assert look("Inventory") is None
    assert look("Breeches") != hat
    assert look("Apprentice's Hat") is hat
    assert drawn == [f"/overlay?card={card}&look={look}&height=590" for card, look in (("new", "last"), ("hat", "found"), ("new", "found"))]


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_cards_are_drawn_in_advance_and_only_once(tmp_path, monkeypatch):
    from PIL import Image

    from app.wicked_app import overlay

    sheets = []

    def draw_sheet(address, work_dir, scale, count):
        sheets.append(address)
        return [Image.new("RGBA", (1, 1))] * count

    monkeypatch.setattr(overlay, "find_game", lambda: 1)
    monkeypatch.setattr(overlay, "window_rect", lambda window: (0, 0, 1920, 1080))
    monkeypatch.setattr(overlay, "draw_sheet", draw_sheet)
    monkeypatch.setattr(overlay, "draw_card", lambda *arguments: Image.new("RGBA", (1, 1)))
    cards = [_card("shop", "Leather Cap", place="shop"), HAT, _card("clay", "Clay", slot=None)]
    item_card = ItemCard(read_cards=lambda: cards, read_answers=dict, reader=ScreenReader(), owners=PlaceOwners(), is_on=True, address="", work_dir=tmp_path)

    item_card.draw_in_advance()
    item_card.draw_in_advance()
    assert sheets == ["/overlay?look=found&sheet=1&height=590&card=hat&card=shop"]

    cards[:] = [_card("new", "Breeches"), HAT]
    item_card.draw_in_advance()
    assert sheets[1:] == ["/overlay?look=found&sheet=1&height=590&card=new"]
    assert len(item_card._pictures) == 3  # both cards and the last pickup


@pytest.mark.skipif(sys.platform != "win32", reason="the overlay needs Windows")
def test_f9_opens_the_card_at_the_right_and_a_list_in_a_shop_closes_it(tmp_path, monkeypatch):
    from PIL import Image

    from app.wicked_app import overlay

    moments, shown = [], []
    owners = PlaceOwners()
    owners.set_lists_place(CARD)
    item_card = ItemCard(read_cards=lambda: [HAT], read_answers=dict, reader=SimpleNamespace(read=lambda picture: [], close=lambda: None), owners=owners, is_on=True, address="", work_dir=tmp_path)
    presses = iter([True, False, False, False, False])  # the second answer is for an impatient press

    def wait(_seconds):
        moments.append(owners.is_open(item_card))
        if len(moments) == 2:
            owners.open("build list", LISTS)
        if len(moments) == 3:
            item_card.stop()

    monkeypatch.setattr(overlay, "HotKey", lambda key: SimpleNamespace(listen=lambda is_wanted: True, was_pressed=lambda: next(presses)))
    monkeypatch.setattr(overlay, "OverlayWindow", lambda: SimpleNamespace(show=lambda image, left, top: shown.append((left, top)), close=lambda: shown.append("closed")))
    monkeypatch.setattr(overlay, "is_game_in_front", lambda: True)
    monkeypatch.setattr(overlay, "find_game", lambda: 1)
    monkeypatch.setattr(overlay, "window_rect", lambda window: (0, 0, 1920, 1080))
    monkeypatch.setattr(overlay, "take_picture", lambda area: Image.new("RGB", (16, 9)))
    monkeypatch.setattr(overlay, "draw_card", lambda *arguments: Image.new("RGBA", (368, 400)))
    monkeypatch.setattr(overlay, "wait_for_key", wait)
    item_card._show_loop()

    assert moments == [True, True, False]
    assert shown == [(1528, 230), "closed"]


@pytest.mark.skipif(sys.platform != "win32", reason="the text recognition needs Windows")
def test_windows_reads_a_name_from_a_picture(monkeypatch):
    from PIL import Image, ImageDraw, ImageFont

    monkeypatch.setattr("app.wicked_app.item_card.READ_TIMEOUT_SECONDS", 120)  # a slow PC on GitHub can need long to start PowerShell
    image = Image.new("RGB", (900, 200), "#101418")
    ImageDraw.Draw(image).text((300, 60), "Dark Leather Breeches", font=ImageFont.truetype("arial.ttf", 40), fill="#8fc0ee")
    reader = ScreenReader()
    try:
        [(text, left, top, height)] = reader.read(image)
        assert (text, 280 < left < 320, 55 < top < 80, 20 < height < 45) == ("Dark Leather Breeches", True, True, True)
        assert len(reader.read(image)) == 1
    finally:
        reader.close()


def test_a_closed_reader_does_not_start_again():
    from PIL import Image

    reader = ScreenReader()
    reader.close()

    assert reader.read(Image.new("RGB", (8, 8))) == []
    assert reader._process is None
