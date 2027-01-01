import pytest

from app.wicked_app.highlights import mark_over_game
from app.wicked_app.marks import COLOURS, MARKS, slot_mark, text_mark


@pytest.mark.parametrize("size", [(77, 80), (80, 83), (154, 159)])
@pytest.mark.parametrize("mark", MARKS)
def test_a_mark_leaves_the_border_and_the_level_of_the_item_free(mark, size):
    width, height = size
    shown = slot_mark(mark, width, height).getchannel("A").load()
    drawn = [(x, y) for x in range(width) for y in range(height) if shown[x, y] > 40]

    assert drawn
    assert min(x for x, _y in drawn) >= 0.035 * width and max(x for x, _y in drawn) < 0.965 * width
    assert min(y for _x, y in drawn) >= 0.035 * width and max(y for _x, y in drawn) < height - 0.035 * width
    assert [(x, y) for x, y in drawn if x > 0.58 * width and y > 0.68 * height] == []


@pytest.mark.parametrize("lines", [1, 2])
@pytest.mark.parametrize("mark", ["wear", "donor", "gem"])
def test_a_mark_at_a_line_leaves_the_text_free(mark, lines):
    picture = text_mark(mark, 80, 451, 24, lines).getchannel("A")

    assert picture.size == (451, 24 * lines)
    assert picture.crop((28, 0, 433, 24 * lines)).getbbox() is None
    assert picture.crop((0, 0, 28, 24 * lines)).getbbox() and picture.crop((433, 0, 451, 24 * lines)).getbbox()


def test_each_mark_has_its_colour_and_only_worth_a_look_has_no_sign():
    for mark, shape in MARKS.items():
        picture = slot_mark(mark, 80, 83)
        red, green, blue, alpha = picture.getpixel((6, 20 if mark == "look" else 6))
        assert alpha > 250 and max(abs(part - int(COLOURS[shape["colour"]][start : start + 2], 16)) for part, start in ((red, 1), (green, 3), (blue, 5))) < 12
        assert (picture.getpixel((11, 11))[3] > 40) == (shape["sign"] is not None)


@pytest.mark.parametrize(
    ("place", "kind", "reasons", "mark"),
    [
        ("shop", "wear", ["build", "perfect"], "wear"),
        ("shop", "look", ["high"], "look"),
        ("shop", "donor", [], None),  # the switch is off
        ("shop", None, [], None),  # protected for another build
        ("bag", "gem", ["donor"], "gem"),
        ("bag", "part", ["build"], "part"),
        ("bag", "look", ["perfect"], None),
        ("bag", "donor", ["perfect"], None),  # the switch is off
        ("stash", "wear", ["build"], "wear"),
        ("sold", "donor", ["donor"], "donor"),
        ("stash", "look", ["perfect"], None),
        ("sold", "look", ["perfect"], None),
        ("equipped", "wear", ["build"], None),
        ("equipped", "gem", ["donor"], None),
    ],
)
def test_the_mark_follows_the_answer(place, kind, reasons, mark):
    assert mark_over_game({"place": place}, {"kind": kind, "reasons": [{"name": name} for name in reasons]}) == mark
