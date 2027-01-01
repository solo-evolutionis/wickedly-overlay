import json
import random

import pytest
from PIL import Image, ImageDraw
from PIL.PngImagePlugin import PngInfo

from app.wicked_app.game_ui import PLACE_IN_CANVAS
from app.wicked_app.shop_on_screen import (
    BAG,
    BAG_TAB,
    BUTTONS,
    BUYBACK,
    CANVAS_SIZE,
    PICTURE_MIDDLE,
    READ_ZOOM,
    SHAPE,
    SHOP,
    SLOT,
    STOCK,
    SeenGrid,
    part_of_screen,
    read_layout,
    sure_marks,
    text_picture,
)


SOLD = {"Anna": ["axe", "bow", "cap", "dagger"], "Bert": ["egg", "flask", "gem", "cap"]}


AREA = SHOP.area()
STOCK_GRID, BAG_GRID = SHOP.grids
PLACES = STOCK_GRID.columns * STOCK_GRID.rows


def _slot(place, grid=STOCK_GRID) -> tuple[int, int, int, int]:
    left, top = grid.slot(place)
    left, top = round(left - AREA[0]), round(top - AREA[1])
    return left, top, left + SLOT[0], top + SLOT[1]


@pytest.fixture
def assets(tmp_path):
    for number, name in enumerate(sorted({name for names in SOLD.values() for name in names})):
        chance = random.Random(number)
        picture = Image.new("RGBA", (420, 420))
        draw = ImageDraw.Draw(picture)
        draw.ellipse((20, 20, 400, 400), fill="#777777")
        for _ in range(14):
            left, top = chance.randrange(60, 300), chance.randrange(60, 300)
            draw.ellipse((left, top, left + 90, top + 90), fill=tuple(chance.randrange(256) for _ in range(3)))
        details = PngInfo()
        details.add_text(PLACE_IN_CANVAS, json.dumps([20 + 10 * number, 80 - 10 * number, 512, 512]))  # no picture is in the middle
        picture.save(tmp_path / f"{name}.png", pnginfo=details)
    return tmp_path


def _cards() -> list[dict[str, object]]:
    return [{"key": f"{merchant}-{name}", "merchant": merchant, "image": f"{name}.png", "rarity": "common"} for merchant, names in SOLD.items() for name in names]


def _shop(assets, names, scale=1.0, magical=(), grid=STOCK_GRID) -> Image.Image:
    shop = Image.new("RGB", (AREA[2] - AREA[0], AREA[3] - AREA[1]), "#1c1c20")
    for place, name in enumerate(names):
        left, top, right, bottom = _slot(place, grid)
        if place in magical:
            shop.paste("#2c3a50", (left, top, right, bottom))
        if name:
            picture = Image.open(assets / f"{name}.png")
            canvas = Image.new("RGBA", (512, 512))
            canvas.paste(picture, tuple(json.loads(picture.info[PLACE_IN_CANVAS])[:2]))
            canvas = canvas.resize((CANVAS_SIZE, CANVAS_SIZE))
            shop.paste(canvas, (round(left + PICTURE_MIDDLE[0] - CANVAS_SIZE / 2), round(top + PICTURE_MIDDLE[1] - CANVAS_SIZE / 2)), canvas)
    return shop.resize((round(shop.width * scale), round(shop.height * scale)))


def _seen(picture, assets, grid=STOCK_GRID) -> SeenGrid:
    return SeenGrid(picture, AREA, grid, assets)


def _keys(found) -> dict[int, list[str]]:
    return {place: [card["key"] for card in cards] for place, cards in found.items()}


@pytest.mark.parametrize("scale", [0.96, 1.92])
def test_the_merchant_and_the_places_come_from_the_pictures(assets, scale):
    grid = _seen(_shop(assets, ["cap", "dagger", "axe", "bow"], scale), assets)
    cards = _cards()

    assert grid.merchant(cards) == "Anna"
    assert _keys(grid.items([card for card in cards if card["merchant"] == "Anna"])) == {0: ["Anna-cap"], 1: ["Anna-dagger"], 2: ["Anna-axe"], 3: ["Anna-bow"]}


def test_a_bright_world_behind_the_empty_places_changes_nothing(assets):
    shop, chance = _shop(assets, ["cap", "dagger", "axe", "bow"]), random.Random(1)
    draw = ImageDraw.Draw(shop)
    for place in range(4, PLACES):
        left, top, right, bottom = _slot(place)
        for _ in range(12):
            x, y = chance.randrange(left, right - 20), chance.randrange(top, bottom - 20)
            draw.rectangle((x, y, x + 25, y + 25), fill=tuple(chance.randrange(256) for _ in range(3)))
    grid, cards = _seen(shop, assets), _cards()

    assert grid.merchant(cards) == "Anna"
    assert _keys(grid.items([card for card in cards if card["merchant"] == "Anna"])) == {0: ["Anna-cap"], 1: ["Anna-dagger"], 2: ["Anna-axe"], 3: ["Anna-bow"]}


def test_items_of_nobody_give_no_merchant(assets):
    cards = [card for card in _cards() if card["merchant"] == "Anna"]

    assert _seen(_shop(assets, ["egg", "flask", "gem"]), assets).merchant(cards) is None
    assert _seen(_shop(assets, []), assets).merchant(cards) is None
    assert _seen(_shop(assets, ["axe"]), assets).merchant([]) is None


def test_two_shops_that_sell_the_same_give_no_merchant(assets):
    cards = _cards()
    cards += [{**card, "merchant": "Carl"} for card in cards if card["merchant"] == "Anna"]

    assert _seen(_shop(assets, ["axe", "bow", "cap"]), assets).merchant(cards) is None


@pytest.mark.parametrize("left", [["axe", "bow"], ["dagger", "cap"], ["egg", "gem"]])
def test_a_shop_is_known_after_you_buy_half_of_it(assets, left):
    assert _seen(_shop(assets, left), assets).merchant(_cards()) == ("Anna" if left[0] in SOLD["Anna"] else "Bert")


def test_one_item_is_not_enough_to_know_a_shop(assets):
    assert _seen(_shop(assets, ["axe"]), assets).merchant(_cards()) is None


def test_the_colour_tells_twins_apart(assets):
    twins = [{"key": key, "merchant": "Anna", "image": "axe.png", "rarity": rarity} for key, rarity in (("plain", "common"), ("one", "magical"), ("two", "magical"))]
    grid = _seen(_shop(assets, ["axe", "axe", "axe"], magical={0, 2}), assets)

    assert _keys(grid.items(twins)) == {0: ["one", "two"], 1: ["plain"], 2: ["one", "two"]}


def test_an_item_that_was_just_sold_is_nowhere(assets):
    found = _seen(_shop(assets, ["bow", "cap"]), assets).items([card for card in _cards() if card["merchant"] == "Anna"])

    assert _keys(found) == {0: ["Anna-bow"], 1: ["Anna-cap"]}


def test_a_card_without_a_picture_file_is_left_out(assets):
    cards = [*_cards(), {"key": "new", "merchant": "Anna", "image": "missing.png", "rarity": "common"}, {"key": "none", "merchant": "Anna", "image": None, "rarity": "common"}]

    assert _seen(_shop(assets, SOLD["Anna"]), assets).merchant(cards) == "Anna"


def test_an_item_with_another_place_in_its_canvas_is_not_found(assets):
    shop = _shop(assets, ["bow", "cap"])
    Image.open(assets / "bow.png").save(assets / "bow.png")  # without its place, as the app saved it before

    assert _keys(_seen(shop, assets).items(_cards()[:4])) == {1: ["Anna-cap"]}


def test_the_bag_is_a_grid_like_the_stock(assets):
    found = _seen(_shop(assets, ["bow", "cap"], 1.92, grid=BAG_GRID), assets, BAG_GRID).items(_cards()[:4])

    assert _keys(found) == {0: ["Anna-bow"], 1: ["Anna-cap"]}


def test_a_new_picture_file_is_read_again(assets):
    shop, cards = _shop(assets, ["bow"]), _cards()[:4]
    bow = (assets / "bow.png").read_bytes()
    (assets / "bow.png").write_bytes((assets / "axe.png").read_bytes())
    assert _seen(shop, assets).items(cards) == {}

    (assets / "bow.png").write_bytes(bow)
    assert _keys(_seen(shop, assets).items(cards)) == {0: ["Anna-bow"]}


def test_a_blue_world_does_not_make_a_twin_magical(assets):
    twins = [{"key": key, "image": "axe.png", "rarity": rarity} for key, rarity in (("plain", "common"), ("blue", "magical"))]

    assert _keys(_seen(_shop(assets, ["axe", "axe"], magical={0, 1}), assets).items(twins)) == {0: ["plain", "blue"], 1: ["plain", "blue"]}
    assert _keys(_seen(_shop(assets, ["axe"], magical={0}), assets).items(twins)) == {0: ["plain", "blue"]}


def test_items_that_look_the_same_get_a_mark_only_with_the_same_answer():
    one, two, hat = ({"key": key} for key in ("one", "two", "hat"))
    found = {0: [one, two], 1: [one, two], 2: [hat]}

    assert sure_marks(found, {"one": "donor", "two": "donor", "hat": "wear"}) == {0: "donor", 1: "donor", 2: "wear"}
    assert sure_marks(found, {"one": "donor", "two": "wear", "hat": None}) == {}
    assert sure_marks(found, {"one": "donor", "two": None, "hat": None}) == {}


def test_more_items_than_the_save_has_get_no_mark():
    hat = {"key": "hat"}

    assert sure_marks({0: [hat], 1: [hat]}, {"hat": "wear"}) == {}


BOTTOM = round((BAG_TAB[3] - BAG_TAB[1]) * READ_ZOOM) + 20


@pytest.mark.parametrize(
    ("tab", "buttons", "expected"),
    [
        ("EQUIPMENT", "SPACE PURCHASE ESC CLOSE V BUYBACK", (SHOP, "equipment")),
        ("E9UlPMENT", "PURCHASE CLOSE BUYBAGK", (SHOP, "equipment")),
        ("0THBR", "PURCHASE CLOSE BUYBACK", (SHOP, "other")),
        ("CONSUMABLES", "PURCHASE CLOSE BUYBACK", (SHOP, None)),
        ("EQUIPMENT", "PURCHASE CLOSE STOCK", (BUYBACK, "equipment")),
        ("EQUIPMENT", "UNEQUIP CLOSE DISCARD", (None, "equipment")),
        ("EQUIPMENT", "TRANSFER CLOSE DEPOSIT SIMILAR", (None, "equipment")),
        ("BUYBACK", "", (None, None)),
    ],
)
def test_the_words_say_which_screen_and_bag_tab_are_open(tab, buttons, expected):
    assert read_layout([(tab, 0, 10), (buttons, 0, BOTTOM)]) == expected


def test_both_texts_are_in_one_picture():
    tab, buttons = (Image.new("RGB", ((area[2] - area[0]) * 2, (area[3] - area[1]) * 2), colour) for area, colour in ((BAG_TAB, "#ff0000"), (BUTTONS, "#0000ff")))
    picture = text_picture(tab, buttons)

    assert picture.getpixel((5, 5)) == (255, 0, 0)
    assert picture.getpixel((5, BOTTOM)) == (0, 0, 255)


def test_the_places_follow_the_size_of_the_game():
    assert part_of_screen((0, 0, *SHAPE), BUTTONS) == BUTTONS
    assert part_of_screen((100, 50, 3940, 2210), (0, 0, *SHAPE)) == (100, 50, 3940, 2210)
    assert part_of_screen((0, 0, 3440, 1440), BUTTONS) is None
    assert [grid.cards for grid in SHOP.grids] == [STOCK, BAG]
    assert STOCK_GRID.slot(STOCK_GRID.columns)[0] == STOCK_GRID.slot(0)[0]
    for grid in SHOP.grids:
        left, top = grid.slot(PLACES - 1)
        assert AREA[0] < grid.left and AREA[1] < grid.top and left + SLOT[0] < AREA[2] and top + SLOT[1] < AREA[3]
