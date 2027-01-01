from app.wicked_app.shop_list import shop_list_content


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
