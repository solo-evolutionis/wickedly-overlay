import random

import pytest
from PIL import Image, ImageDraw

from app.wicked_app.shop_on_screen import COLUMNS, GRID, ITEM_SIZE, ROWS, TABS, ShopGrid, is_shop_on_screen, item_area, part_of_shop


SOLD = {"Anna": ["axe", "bow", "cap", "dagger"], "Bert": ["egg", "flask", "gem", "cap"]}


def _line(text: str) -> tuple[str, int, int]:
    return text, 0, 0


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
        picture.save(tmp_path / f"{name}.png")
    return tmp_path


def _cards() -> list[dict[str, object]]:
    return [{"key": f"{merchant}-{name}", "merchant": merchant, "image": f"{name}.png", "rarity": "common"} for merchant, names in SOLD.items() for name in names]


def _shop(assets, names, scale=1.0, magical=()) -> Image.Image:
    shop = Image.new("RGB", (GRID[2] - GRID[0], GRID[3] - GRID[1]), "#1c1c20")
    for place, name in enumerate(names):
        left, top, right, bottom = map(round, item_area(place))
        if place in magical:
            shop.paste("#2c3a50", (left, top, right, bottom))
        if name:
            picture = Image.open(assets / f"{name}.png").resize((ITEM_SIZE - 5, ITEM_SIZE - 5))
            shop.paste(picture, (left + 2, top + 4), picture)
    return shop.resize((round(shop.width * scale), round(shop.height * scale)))


def _keys(found) -> dict[int, list[str]]:
    return {place: [card["key"] for card in cards] for place, cards in found.items()}


@pytest.mark.parametrize("scale", [0.96, 1.92])
def test_the_merchant_and_the_places_come_from_the_pictures(assets, scale):
    grid = ShopGrid(_shop(assets, ["cap", "dagger", "axe", "bow"], scale), assets)
    cards = _cards()

    assert grid.merchant(cards) == "Anna"
    assert _keys(grid.items([card for card in cards if card["merchant"] == "Anna"])) == {0: ["Anna-cap"], 1: ["Anna-dagger"], 2: ["Anna-axe"], 3: ["Anna-bow"]}


def test_a_bright_world_behind_the_empty_places_changes_nothing(assets):
    shop, chance = _shop(assets, ["cap", "dagger", "axe", "bow"]), random.Random(1)
    draw = ImageDraw.Draw(shop)
    for place in range(4, COLUMNS * ROWS):
        left, top, right, bottom = map(round, item_area(place))
        for _ in range(12):
            x, y = chance.randrange(left, right - 20), chance.randrange(top, bottom - 20)
            draw.rectangle((x, y, x + 25, y + 25), fill=tuple(chance.randrange(256) for _ in range(3)))
    grid, cards = ShopGrid(shop, assets), _cards()

    assert grid.merchant(cards) == "Anna"
    assert _keys(grid.items([card for card in cards if card["merchant"] == "Anna"])) == {0: ["Anna-cap"], 1: ["Anna-dagger"], 2: ["Anna-axe"], 3: ["Anna-bow"]}


def test_items_of_nobody_give_no_merchant(assets):
    cards = [card for card in _cards() if card["merchant"] == "Anna"]

    assert ShopGrid(_shop(assets, ["egg", "flask", "gem"]), assets).merchant(cards) is None
    assert ShopGrid(_shop(assets, []), assets).merchant(cards) is None
    assert ShopGrid(_shop(assets, ["axe"]), assets).merchant([]) is None


def test_two_shops_that_sell_the_same_give_no_merchant(assets):
    cards = _cards()
    cards += [{**card, "merchant": "Carl"} for card in cards if card["merchant"] == "Anna"]

    assert ShopGrid(_shop(assets, ["axe", "bow", "cap"]), assets).merchant(cards) is None


@pytest.mark.parametrize("left", [["axe", "bow"], ["dagger", "cap"], ["egg", "gem"]])
def test_a_shop_is_known_after_you_buy_half_of_it(assets, left):
    assert ShopGrid(_shop(assets, left), assets).merchant(_cards()) == ("Anna" if left[0] in SOLD["Anna"] else "Bert")


def test_one_item_is_not_enough_to_know_a_shop(assets):
    assert ShopGrid(_shop(assets, ["axe"]), assets).merchant(_cards()) is None


def test_the_colour_tells_twins_apart(assets):
    twins = [{"key": key, "merchant": "Anna", "image": "axe.png", "rarity": rarity} for key, rarity in (("plain", "common"), ("one", "magical"), ("two", "magical"))]
    grid = ShopGrid(_shop(assets, ["axe", "axe", "axe"], magical={0, 2}), assets)

    assert _keys(grid.items(twins)) == {0: ["one", "two"], 1: ["plain"], 2: ["one", "two"]}


def test_an_item_that_was_just_sold_is_nowhere(assets):
    found = ShopGrid(_shop(assets, ["bow", "cap"]), assets).items([card for card in _cards() if card["merchant"] == "Anna"])

    assert _keys(found) == {0: ["Anna-bow"], 1: ["Anna-cap"]}


def test_a_card_without_a_picture_file_is_left_out(assets):
    cards = [*_cards(), {"key": "new", "merchant": "Anna", "image": "missing.png", "rarity": "common"}, {"key": "none", "merchant": "Anna", "image": None, "rarity": "common"}]

    assert ShopGrid(_shop(assets, SOLD["Anna"]), assets).merchant(cards) == "Anna"


def test_only_a_shop_has_both_tabs():
    assert is_shop_on_screen([_line("Vendor"), _line("Stock"), _line("Buyback")])
    assert is_shop_on_screen([_line("Stock Buyback")])
    assert not is_shop_on_screen([_line("Stock")])
    assert not is_shop_on_screen([])


def test_the_places_follow_the_size_of_the_game():
    assert part_of_shop((0, 0, 2000, 1125), TABS) == TABS
    assert part_of_shop((100, 50, 3940, 2210), (0, 0, 2000, 1125)) == (100, 50, 3940, 2210)
    assert part_of_shop((0, 0, 3440, 1440), TABS) is None
    assert item_area(COLUMNS)[0] == item_area(0)[0]
