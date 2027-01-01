from types import SimpleNamespace

import pytest
from PIL import Image

from app.wicked_app import shop_watch
from app.wicked_app.shop_on_screen import GRID, item_area
from app.wicked_app.shop_watch import LOOKS_PER_GRID, ShopWatch, draw_frames


TABS = [("Vendor", 0, 0), ("Stock", 0, 0), ("Buyback", 0, 0)]
HAT = {"key": "hat", "merchant": "Anna", "image": "hat.png"}
CAP = {"key": "cap", "merchant": "Anna", "image": "cap.png"}
REASONS = {"hat": [{"name": "high", "word": "High roll", "detail": ""}], "cap": []}


class FakeWindow:
    def __init__(self, shown):
        self._shown = shown

    def show(self, picture, left, top):
        self._shown[self] = (picture.size, left, top)

    def hide(self):
        self._shown.pop(self, None)

    def close(self):
        self._shown.pop(self, None)


@pytest.fixture
def game(monkeypatch, tmp_path):
    """A game of 2000 x 1125 with a shop of Anna. The test changes what is on the screen."""
    state = SimpleNamespace(tabs=TABS, colour="#202020", merchant="Anna", size=(2000, 1125), shown={}, drawn=[], grids=0, cards=[HAT, CAP], reasons=REASONS, items={})

    def grid(picture, assets):
        state.grids += 1
        return SimpleNamespace(merchant=lambda cards: state.merchant, items=lambda cards: state.items)

    def draw_card(address, work_dir, scale):
        state.drawn.append(address)
        return Image.new("RGBA", (300, 200))

    monkeypatch.setattr(shop_watch, "ShopGrid", grid)
    take = lambda area: Image.new("RGB", (area[2] - area[0], area[3] - area[1]), state.colour)
    state.overlay = SimpleNamespace(
        find_game=lambda: 1,
        window_rect=lambda window: (0, 0, *state.size),
        copy_screen=take,
        take_picture=take,
        card_scale=lambda area: 1.0,
        draw_card=draw_card,
        OverlayWindow=lambda: FakeWindow(state.shown),
    )
    state.watch = ShopWatch(
        read_shops=lambda: (state.cards, state.reasons),
        reader=SimpleNamespace(read=lambda picture: state.tabs),
        assets=tmp_path,
        is_on=True,
        address="",
        work_dir=tmp_path,
    )
    state.look = lambda: state.watch.look(state.overlay)
    return state


def _look_again_at_items(game) -> None:
    for _ in range(LOOKS_PER_GRID):
        game.look()


def test_an_open_shop_shows_its_own_list(game):
    assert game.look() is True
    assert game.drawn == ["/overlay?list=1&shop=Anna"]
    assert list(game.shown.values()) == [((300, 200), 1516, 205)]


def test_nothing_is_shown_outside_a_shop_or_on_another_shape(game):
    game.tabs = [("Inventory", 0, 0)]
    assert game.look() is False
    game.tabs, game.size = TABS, (3440, 1440)
    assert game.look() is False
    assert (game.drawn, game.shown) == ([], {})


def test_the_items_are_compared_again_only_after_a_change(game):
    game.items = {0: [HAT], 1: [CAP]}
    game.look()
    _look_again_at_items(game)
    assert game.grids == 1

    game.colour = "#808080"
    _look_again_at_items(game)
    assert game.grids == 2
    assert len(game.drawn) == 1  # the list is still the same

    game.cards = [HAT]
    game.reasons = {"hat": [{"name": "perfect", "word": "Perfect roll", "detail": ""}]}
    _look_again_at_items(game)
    assert (game.grids, len(game.drawn)) == (3, 2)


def test_another_tab_hides_the_list_and_the_stock_brings_it_back(game):
    game.look()
    game.merchant, game.colour = None, "#808080"
    _look_again_at_items(game)
    assert game.shown == {}

    game.merchant, game.colour = "Anna", "#202020"
    _look_again_at_items(game)
    assert len(game.shown) == 1


def test_the_list_goes_away_with_the_shop(game):
    game.look()
    game.watch.hide()
    assert game.shown == {}

    game.look()
    assert len(game.shown) == 1
    assert len(game.drawn) == 1


def test_the_list_has_only_items_that_are_on_the_screen(game):
    game.items = {0: [HAT], 1: [CAP]}
    game.look()
    game.items, game.colour = {0: [CAP]}, "#808080"  # you buy the hat, and the save still has it in the shop
    _look_again_at_items(game)

    assert game.drawn == ["/overlay?list=1&shop=Anna&item=hat", "/overlay?list=1&shop=Anna"]
    assert len(game.shown) == 1


def test_only_items_with_a_reason_get_a_frame(game, monkeypatch):
    framed = []
    monkeypatch.setattr(shop_watch, "draw_frames", lambda size, places: framed.append(places) or Image.new("RGBA", size))
    game.items = {0: [CAP], 1: [HAT], 2: [CAP, HAT]}
    game.look()
    assert framed == [[1, 2]]
    assert len(game.shown) == 2

    game.items, game.colour = {0: [CAP]}, "#808080"
    _look_again_at_items(game)
    assert len(game.shown) == 1  # only the list

    game.watch.hide()
    assert game.shown == {}


def test_a_frame_is_around_the_item_and_leaves_it_visible():
    frames = draw_frames(((GRID[2] - GRID[0]) * 2, (GRID[3] - GRID[1]) * 2), [6])
    left, top, right, bottom = (round(edge * 2) for edge in item_area(6))

    assert frames.getchannel("A").getbbox() == (left, top, right + 1, bottom + 1)
    assert frames.getpixel(((left + right) // 2, (top + bottom) // 2))[3] == 0
