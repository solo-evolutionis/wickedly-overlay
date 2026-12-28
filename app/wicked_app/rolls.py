"""How good a roll is. CONTEXT.md explains the words. No other file decides this."""

from __future__ import annotations

from typing import Any

from .game_rules import value_at_level


MOST_STEPS = 10  # some value curves go on, but no item level allows more
PERFECT, LEVEL_BEST, HIGH, FAIR, LOW = "Perfect", "Level best", "High", "Fair", "Low"


def judge_step(step: int, item_level: int, curve: list[Any], level_limits: dict[str, Any]) -> dict[str, Any]:
    """The word for a roll, its place in the level range, and both places on a bar as wide as the game range."""
    first, last = curve[0][0], min(curve[-1][0], MOST_STEPS)
    highest = min(_nearest_step(level_limits["max"], item_level), last)
    lowest = min(max(_nearest_step(level_limits["min"], item_level), first), highest)
    step = min(max(step, first), last)
    if step >= highest:
        word, place = PERFECT if step == last else LEVEL_BEST, 100
    else:
        place = max(0, 100 * (step - lowest) / (highest - lowest)) if highest > lowest else 0
        word = _word_at(place)
    return {
        "word": word,
        "roll": round(place),
        "barRoll": round(100 * (step - first) / (last - first)),
        "barLimit": round(100 * (highest - first) / (last - first)),
        "levelBest": value_at_level(curve, highest),
        "gameBest": value_at_level(curve, last),
    }


def judge_score(score: int) -> dict[str, Any]:
    """Without a step only the place in the game range is known, so the level range cannot be used."""
    return {"word": PERFECT if score >= 100 else _word_at(score), "roll": score, "barRoll": score, "barLimit": 100}


def count_words(card: dict[str, Any], *words: str) -> tuple[int, int]:
    rolls = [effect for effect in card["effects"] if not effect["fixed"]]
    return sum(effect["word"] in words for effect in rolls), len(rolls)


def item_word(card: dict[str, Any]) -> str:
    """The best roll names the item. A top word that only some rolls reach says how many."""
    found = {effect["word"] for effect in card["effects"]}
    word = next((word for word in (PERFECT, LEVEL_BEST, HIGH, FAIR, LOW) if word in found), None)
    if word is None:
        return "Roll not known" if count_words(card)[1] else ""
    if word not in (PERFECT, LEVEL_BEST):
        return f"{word} roll"
    return top_word(card, word)


def top_word(card: dict[str, Any], word: str) -> str:
    count, total = count_words(card, *((PERFECT,) if word == PERFECT else (PERFECT, LEVEL_BEST)))
    if count < total:
        return f"{word} on {count} of {total}"
    return "Perfect roll" if word == PERFECT else word


def _nearest_step(limit: list[Any], item_level: int) -> int:
    # Not proven: the saves seen so far fit rounding down as well.
    return int(value_at_level(limit, item_level) + 0.5)


def _word_at(place: float) -> str:
    if place >= 200 / 3:
        return HIGH
    return FAIR if place >= 100 / 3 else LOW
