import pytest

from app.wicked_app.rolls import item_word, judge_score, judge_step

LIMITS = {"min": [[1, 0], [4, 0], [30, 5], [40, 5]], "max": [[1, 3], [4, 3], [35, 10]]}
CURVE = [[0, 5], [10, 15]]


@pytest.mark.parametrize(
    ("item_level", "step", "word"),
    [
        (3, 0, "Low"), (3, 1, "Fair"), (3, 2, "High"), (3, 3, "Level best"),
        (13, 2, "Low"), (13, 3, "Fair"), (13, 4, "High"), (13, 5, "Level best"),
        (40, 5, "Low"), (40, 7, "Fair"), (40, 9, "High"), (40, 10, "Perfect"),
    ],
)  # fmt: skip
def test_the_word_follows_the_level_range(item_level, step, word):
    assert judge_step(step, item_level, CURVE, LIMITS)["word"] == word


def test_the_bar_shows_the_whole_game_range():
    judged = judge_step(2, 3, CURVE, LIMITS)

    assert (judged["barRoll"], judged["barLimit"], judged["levelBest"], judged["gameBest"]) == (20, 30, 8, 15)


def test_the_limit_goes_to_the_nearest_step():
    assert judge_step(3, 6, CURVE, LIMITS)["word"] == "Level best"  # the limit is 3.45
    assert judge_step(3, 8, CURVE, LIMITS)["word"] == "High"  # the limit is 3.90


def test_an_enchantment_that_ends_early_can_be_perfect_early():
    assert judge_step(5, 13, [[0, 5], [5, 15]], LIMITS)["word"] == "Perfect"
    assert judge_step(5, 40, [[0, 5], [5, 15]], LIMITS)["word"] == "Perfect"


def test_steps_that_no_item_can_reach_do_not_count():
    judged = judge_step(10, 40, [[0, 0], [41, 41]], LIMITS)

    assert (judged["word"], judged["gameBest"]) == ("Perfect", 10)


def test_a_roll_below_the_level_range_is_low():
    assert judge_step(1, 40, CURVE, LIMITS)["roll"] == 0


def test_without_a_step_there_is_no_level_best():
    assert [judge_score(score)["word"] for score in (100, 99, 40, 0)] == ["Perfect", "High", "Fair", "Low"]


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        (["Perfect", "Perfect"], "Perfect roll"),
        (["Perfect", "Level best"], "Perfect on 1 of 2"),
        (["Level best"], "Level best"),
        (["Level best", "Low"], "Level best on 1 of 2"),
        (["Level best", None], "Level best on 1 of 2"),
        (["High", "Low"], "High roll"),
        ([None], "Roll not known"),
        ([], ""),
    ],
)
def test_the_best_roll_names_the_item(words, expected):
    assert item_word({"effects": [{"word": word, "fixed": False} for word in words]}) == expected


def test_fixed_effects_do_not_count():
    assert item_word({"effects": [{"word": "Level best", "fixed": False}, {"word": None, "fixed": True}]}) == "Level best"
