from types import SimpleNamespace

import pytest
from PIL import Image

from app.wicked_app import screen_watch
from app.wicked_app.details_panel import PanelMark
from app.wicked_app.item_screens import BAG, BAG_TAB, INVENTORY, LAYOUTS, PANEL_SIZE, READ_ZOOM, SHOP, SLOT, SOLD, STASH, STOCK
from app.wicked_app.places import CARD, LISTS, PlaceOwners
from app.wicked_app.screen_watch import LOOKS_PER_GRID, MARK_LEFT, PANEL_TEXT, ScreenWatch, draw_marks, draw_panel_marks


BOTTOM = round((BAG_TAB[3] - BAG_TAB[1]) * READ_ZOOM) + 20
IN_SHOP = [("EQUIPMENT", 0, 10, 20), ("PURCHASE CLOSE BUYBACK", 0, BOTTOM, 20)]
IN_OTHER_TAB = [("OTHER", 0, 10, 20), ("PURCHASE CLOSE BUYBACK", 0, BOTTOM, 20)]
IN_UNKNOWN_TAB = [("CONSUMABLES", 0, 10, 20), ("PURCHASE CLOSE BUYBACK", 0, BOTTOM, 20)]
IN_BUYBACK = [("EQUIPMENT", 0, 10, 20), ("PURCHASE CLOSE STOCK", 0, BOTTOM, 20)]
IN_BAG = [("EQUIPMENT", 0, 10, 20), ("EQUIP UNEQUIP CLOSE DISCARD", 0, BOTTOM, 20)]
IN_CHEST = [("EQUIPMENT", 0, 10, 20), ("TRANSFER CLOSE DEPOSIT SIMILAR", 0, BOTTOM, 20)]
SHOP_AREA_SIZE = (SHOP.area()[2] - SHOP.area()[0], SHOP.area()[3] - SHOP.area()[1])
HAT = {"key": "hat", "merchant": "Anna", "place": "shop", "image": "hat.png"}
CAP = {"key": "cap", "merchant": "Anna", "place": "shop", "image": "cap.png"}
AXE = {"key": "axe", "place": "bag", "image": "axe.png"}
BOOT = {"key": "boot", "place": "stash", "image": "boot.png"}
BELT = {"key": "belt", "place": "sold", "image": "belt.png"}
WORN = {"key": "worn", "place": "equipped", "image": "worn.png"}
ANSWERS = {
    "hat": {"kind": "look", "reasons": [{"name": "high"}]},
    "cap": {"kind": None, "reasons": []},
    "axe": {"kind": "wear", "reasons": [{"name": "build"}]},
    "boot": {"kind": "wear", "reasons": [{"name": "build"}]},
    "belt": {"kind": "donor", "reasons": [{"name": "donor"}]},
    "worn": {"kind": "wear", "reasons": [{"name": "build"}]},
}


class FakeWindow:
    def __init__(self, shown):
        self._shown = shown
        self._loaded = None

    def prepare(self, picture, left, top):
        self._loaded = (picture.size, left, top)
        if self in self._shown:
            self.show_again()

    def show_again(self):
        self._shown[self] = self._loaded

    def show(self, picture, left, top):
        self.prepare(picture, left, top)
        self.show_again()

    def hide(self):
        self._shown.pop(self, None)

    def close(self):
        self._shown.pop(self, None)


@pytest.fixture
def game(monkeypatch, tmp_path):
    """A game of 2000 x 1125 with a shop of Anna. The test changes what is on the screen."""
    state = SimpleNamespace(text=IN_SHOP, reads=0, marks=[], colour="#202020", merchant="Anna", size=(2000, 1125), shown={}, drawn=[], grids=0, cards=[HAT, CAP, AXE, BOOT, BELT, WORN], answers=ANSWERS, items={}, bag={}, stash={}, sold={}, asked=[], panel="#101010", panel_reads=0, lines=[], keys=[True, True, True], owners=PlaceOwners())

    def seen_grid(picture, area, grid, assets):
        state.grids += grid.cards == STOCK
        found = {STOCK: state.items, BAG: state.bag, STASH: state.stash, SOLD: state.sold}[grid.cards]

        def items(cards):
            state.asked.append((grid.cards, [card["key"] for card in cards]))
            return found if cards else {}

        return SimpleNamespace(merchant=lambda cards: state.merchant, items=items)

    def read(picture):
        if picture.width == round(PANEL_SIZE[0] * READ_ZOOM):
            state.panel_reads += 1
            return []
        state.reads += 1
        return state.text

    def draw(size, area, marks):
        state.marks.append({grid.cards: found for grid, found in marks})
        return Image.new("RGBA", size)

    def draw_card(address, work_dir, scale):
        state.drawn.append(address)
        return Image.new("RGBA", (300, 200))

    monkeypatch.setattr(screen_watch, "SeenGrid", seen_grid)
    monkeypatch.setattr(screen_watch, "draw_marks", draw)
    monkeypatch.setattr(screen_watch, "panel_marks", lambda lines, cards, answers: state.asked.append(("panel", [card["key"] for card in cards])) or state.lines)
    panels = [layout.panel() for layout in LAYOUTS]
    take = lambda area: Image.new("RGB", (area[2] - area[0], area[3] - area[1]), state.panel if area in panels else state.colour)
    state.overlay = SimpleNamespace(
        find_game=lambda: 1,
        window_rect=lambda window: (0, 0, *state.size),
        copy_screen=take,
        take_picture=take,
        card_scale=lambda area: 1.0,
        draw_card=draw_card,
        OverlayWindow=lambda: FakeWindow(state.shown),
    )
    state.watch = ScreenWatch(
        read_cards=lambda: (state.cards, state.answers),
        read_keys=lambda: state.keys,
        reader=SimpleNamespace(read=read),
        owners=state.owners,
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
    assert game.drawn == ["/overlay?list=1&shop=Anna&height=590"]
    assert list(game.shown.values()) == [((300, 200), 1675, 240)]
    assert game.owners.place_now(LISTS) == CARD


def test_what_a_key_opened_takes_the_place_of_the_list_until_it_closes(game):
    game.items = {0: [HAT]}
    game.look()
    assert len(game.shown) == 2  # the list and the marks

    for home in (CARD, LISTS):
        game.owners.open("asked", home)
        _look_again_at_items(game)
        assert len(game.shown) == 1  # only the marks
        game.owners.close("asked")
        game.look()
        assert len(game.shown) == 2
    assert len(game.drawn) == 1


def test_the_lists_give_way_while_you_compare_an_item(game):
    game.items = {0: [HAT]}
    game.look()
    assert len(game.shown) == 2  # the list and the marks

    _read_other_text(game, [*IN_SHOP, ("EQUIPPED", 21, BOTTOM + 60, 30)], "#808080")
    game.look()
    assert list(game.shown.values()) == [(SHOP_AREA_SIZE, *SHOP.area()[:2])]
    assert game.owners.place_now(LISTS) is None

    _read_other_text(game, IN_SHOP, "#202020")
    game.look()
    assert len(game.shown) == 2
    assert game.owners.place_now(LISTS) == CARD
    assert len(game.drawn) == 1


def test_a_list_that_opens_first_keeps_the_place(game):
    game.owners.open("shops", LISTS)
    game.look()
    assert game.shown == {}


def test_with_the_highlights_off_an_open_list_still_learns_that_it_is_in_a_shop(game):
    game.watch.is_on = False
    assert game.look() is True
    assert game.owners.place_now(LISTS) == CARD
    assert (game.grids, game.shown) == (0, {})


def test_another_switch_draws_the_line_with_keys_again(game):
    game.look()
    game.keys = [True, False, True]
    game.watch.save_was_read()  # as the settings page does
    _look_again_at_items(game)
    assert len(game.drawn) == 2


def test_nothing_is_shown_on_an_unknown_screen_or_on_another_shape(game):
    game.text, game.colour = [("EQUIPMENT", 0, 10, 20), ("CRAFT CLOSE", 0, BOTTOM, 20)], "#808080"
    assert game.look() is False
    game.text, game.size = IN_SHOP, (3440, 1440)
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

    game.cards, game.items = [HAT, AXE], {0: [HAT]}
    game.answers = {**ANSWERS, "hat": {"kind": "look", "reasons": [{"name": "perfect"}]}}
    game.watch.save_was_read()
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

    assert game.drawn == ["/overlay?list=1&shop=Anna&item=hat&height=590", "/overlay?list=1&shop=Anna&height=590"]
    assert len(game.shown) == 1


def _read_other_text(game, text, colour) -> None:
    game.text, game.colour = text, colour
    game.look()


def test_the_shop_and_the_bag_get_their_marks(game):
    game.items, game.bag = {0: [CAP], 1: [HAT], 2: [CAP, HAT]}, {4: [AXE]}
    game.look()

    assert game.marks == [{STOCK: {1: "look"}, BAG: {4: "wear"}}]
    assert len(game.shown) == 2

    _look_again_at_items(game)
    assert len(game.marks) == 1  # the same marks are drawn once

    game.watch.hide()
    assert game.shown == {}


def test_the_marks_follow_after_a_purchase(game):
    game.items, game.bag = {1: [HAT]}, {4: [AXE]}
    game.look()
    game.items, game.bag, game.colour = {}, {0: [AXE]}, "#808080"
    _look_again_at_items(game)

    assert game.marks[-1] == {STOCK: {}, BAG: {0: "wear"}}


def test_another_bag_tab_changes_the_marks_at_once(game):
    game.bag = {4: [AXE]}
    game.look()
    game.bag = {}
    _read_other_text(game, IN_OTHER_TAB, "#808080")

    assert len(game.shown) == 1  # only the list


def test_a_bag_tab_that_is_not_known_gets_no_marks_but_the_stock_does(game):
    game.text, game.items, game.bag = IN_UNKNOWN_TAB, {1: [HAT]}, {4: [AXE]}
    game.look()

    assert game.marks == [{STOCK: {1: "look"}, BAG: {}}]


def test_buyback_marks_what_you_sold_and_has_no_shop_list(game):
    game.items, game.bag, game.sold = {1: [HAT]}, {4: [AXE]}, {2: [BELT]}
    game.look()
    game.asked.clear()
    _read_other_text(game, IN_BUYBACK, "#808080")

    assert game.marks[-1] == {SOLD: {2: "donor"}, BAG: {4: "wear"}}
    assert [asked for asked in game.asked if asked[0] != "panel"] == [(SOLD, ["belt"]), (BAG, ["axe"])]
    assert len(game.shown) == 1  # only the marks
    assert game.owners.place_now(LISTS) == CARD


def test_the_inventory_marks_the_bag_and_leaves_room_for_the_lists_at_the_right(game):
    game.text, game.bag = IN_BAG, {4: [AXE]}
    assert game.look() is True

    assert game.marks == [{BAG: {4: "wear"}}]
    assert game.drawn == []
    assert game.owners.place_now(LISTS) == CARD


def test_a_chest_marks_its_items_and_the_bag_and_has_no_room_for_lists(game):
    game.text, game.bag, game.stash = IN_CHEST, {4: [AXE]}, {39: [BOOT]}
    game.owners.open("shops", LISTS)
    game.look()

    assert game.marks == [{STASH: {39: "wear"}, BAG: {4: "wear"}}]
    assert not game.owners.is_open("shops")
    assert game.owners.place_now(LISTS) is None


def test_the_item_card_covers_the_marks_of_the_chest(game):
    game.text, game.bag, game.stash = IN_CHEST, {4: [AXE]}, {3: [BOOT]}
    game.look()
    game.owners.open("item", CARD)
    _look_again_at_items(game)
    assert game.marks[-1] == {BAG: {4: "wear"}}

    game.owners.close("item")
    _look_again_at_items(game)
    assert game.marks[-1] == {STASH: {3: "wear"}, BAG: {4: "wear"}}


def test_items_that_move_are_looked_at_in_the_next_look(game):
    game.text, game.bag = IN_BAG, {4: [AXE]}
    game.look()
    game.look()
    game.bag, game.colour = {}, "#808080"  # the player scrolls or sorts
    game.look()

    assert game.shown == {}


def test_a_wanted_line_gets_its_mark_when_the_panel_stands_still(game):
    game.text, game.lines = IN_BAG, [PanelMark("wear", 424, 2)]
    game.look()
    assert (game.panel_reads, game.shown) == (0, {})

    game.look()
    left, top, _right, _bottom = INVENTORY.panel()
    assert [corner for _size, *corner in game.shown.values()] == [[left + MARK_LEFT, top]]
    assert game.asked[-1] == ("panel", ["axe", "worn"])

    _look_again_at_items(game)
    assert game.panel_reads == 1  # the same panel is read once


@pytest.mark.parametrize("change", ["other item", "other tab", "other screen", "closed"])
def test_the_mark_at_a_line_goes_away_at_once(game, change):
    game.text, game.lines = IN_BAG, [PanelMark("wear", 424, 2)]
    game.look()
    game.look()
    assert len(game.shown) == 1

    if change == "other item":
        game.panel = "#606060"
        game.watch._is_panel_new(game.overlay)  # as the loop does between two looks
    elif change == "closed":
        game.watch.hide()
    else:
        _read_other_text(game, IN_CHEST if change == "other screen" else [("OTHER", 0, 10, 20), IN_BAG[1]], "#808080")
    assert game.shown == {}


def test_a_panel_without_a_wanted_line_gets_no_window(game):
    game.text = IN_BAG
    _look_again_at_items(game)

    assert (game.panel_reads, game.shown) == (1, {})


def test_a_new_answer_reads_the_panel_again(game):
    game.text = IN_BAG
    _look_again_at_items(game)
    game.lines, game.answers = [PanelMark("donor", 400, 1)], {**ANSWERS, "axe": {"kind": "donor", "reasons": [{"name": "donor"}]}}
    game.watch.save_was_read()
    _look_again_at_items(game)

    assert (game.panel_reads, len(game.shown)) == (2, 1)


def test_an_unknown_bag_tab_gets_no_marks_at_lines(game):
    game.text, game.lines = [("CONSUMABLES", 0, 10, 20), IN_BAG[1]], [PanelMark("wear", 424, 2)]
    _look_again_at_items(game)

    assert game.shown == {}


@pytest.mark.parametrize("scale", [0.96, 1.28, 1.92])
def test_the_marks_at_lines_are_outside_the_part_that_is_compared(scale):
    marks = draw_panel_marks(scale, [PanelMark("wear", 424, 2), PanelMark("gem", 327, 1)]).getchannel("A")
    left, right = ((edge - MARK_LEFT) * scale for edge in PANEL_TEXT)

    assert marks.getbbox()
    assert marks.crop((round(left), 0, round(right), marks.height)).getbbox() is None


def test_an_open_list_moves_only_when_two_looks_say_the_screen_is_closed(monkeypatch):
    places, looks = [], iter([True, False, True, False, False])
    watch = ScreenWatch(
        read_cards=None, read_keys=None, reader=None, owners=SimpleNamespace(set_lists_place=places.append), assets=None, is_on=True, address="", work_dir=None
    )

    def look(_overlay):
        is_open = next(looks)
        places.append(is_open)
        return is_open

    def wait(_overlay, _seconds):
        if len([place for place in places if isinstance(place, bool)]) == 5:
            watch.stop()

    monkeypatch.setattr(watch, "look", look)
    monkeypatch.setattr(watch, "_wait", wait)
    game = {"use_real_pixels": lambda: None, "is_game_in_front": lambda: True, "handle_messages": lambda: None}
    monkeypatch.setattr("app.wicked_app.overlay", SimpleNamespace(**game), raising=False)
    watch._loop()

    assert places == [True, False, True, False, False, LISTS]


def test_an_unknown_merchant_leaves_the_marks_in_the_bag(game):
    game.merchant, game.bag = None, {4: [AXE]}
    game.look()

    assert game.marks == [{STOCK: {}, BAG: {4: "wear"}}]
    assert game.drawn == []


def test_the_same_text_is_read_once_and_unclear_text_again(game):
    _look_again_at_items(game)
    assert game.reads == 1

    _read_other_text(game, IN_UNKNOWN_TAB, "#808080")
    game.look()
    assert game.reads == 3


def test_cards_that_could_not_be_read_are_read_again(game):
    game.cards = None
    with pytest.raises(TypeError):
        game.look()
    game.watch.hide()  # as the loop does
    game.cards, game.bag = [HAT, CAP, AXE], {4: [AXE]}
    game.look()

    assert game.marks == [{STOCK: {}, BAG: {4: "wear"}}]


def test_the_marks_are_on_their_own_slots():
    area = SHOP.area()
    size = ((area[2] - area[0]) * 2, (area[3] - area[1]) * 2)
    for grid in SHOP.grids:
        left, top = grid.slot(6)
        left, top = (left - area[0]) * 2, (top - area[1]) * 2
        box = draw_marks(size, area, [(grid, {6: "wear"})]).getchannel("A").getbbox()

        assert left < box[0] and top < box[1] and box[2] < left + SLOT[0] * 2 and box[3] < top + SLOT[1] * 2
