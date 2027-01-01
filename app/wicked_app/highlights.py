from __future__ import annotations

from typing import Any, Iterable

from .equipment import HAVE, SHOP_PLACES, tier
from .rolls import HIGH, LEVEL_BEST, PERFECT, count_words, top_word


OPTION_PREFIX = "highlight-"
# In the order of importance. The first reason is the title of the card. The second part says if it starts on.
REASONS = {
    "build": ("Needed for your build", True),
    "donor": ("Donor or gem source for your build", True),
    "perfect": ("Perfect roll", True),
    "level-best": ("Level best", True),
    "better": ("Better than what you wear", True),
    "legendary": ("Legendary", True),
    "high": ("High roll", True),
    "higher-level": ("Higher item level than yours", True),
    "enchanted": ("Any gear with an enchantment", False),
}
REASON_OF_KIND = {"wear": "build", "part": "build", "donor": "donor", "gem": "donor"}
BUILD_REASONS = set(REASON_OF_KIND.values())


def item_answers(cards: Iterable[dict[str, Any]], advice: dict[str, Any] | None, enabled: set[str]) -> dict[str, dict[str, Any]]:
    """What to do with each card and why, by its key. Every page and every card over the game shows this answer."""
    cards = list(cards)
    worn = [card for card in cards if card["place"] == "equipped"]
    wanted = advice["cards"] if advice else {}
    has_build = bool(advice and advice["total"])
    return {card["key"]: item_answer(card, worn, wanted.get(card["id"]), enabled, has_build) for card in cards}


def item_answer(
    card: dict[str, Any], worn: Iterable[dict[str, Any]], wanted: dict[str, Any] | None, enabled: set[str], has_build: bool
) -> dict[str, Any]:
    """The kind is wear, part, donor, gem, look or None. The parts are the enchantments and gems of the item that the build wants. A switch takes a reason away, but not the advice of the build."""
    reasons = highlight_reasons(card, worn, wanted, enabled & BUILD_REASONS if card["place"] == "later" else enabled)
    note = wanted["note"] if wanted else ""
    if wanted and wanted["kind"]:
        kind, word, detail = wanted["kind"], wanted["word"], wanted["detail"]
    elif reasons:
        first, *others = reasons
        kind, word = "look", (card["rollWord"] or first["word"]) if first["name"] == "enchanted" else first["word"]
        detail = ", ".join(reason["word"] for reason in others) or (first["detail"] if first["name"] == "higher-level" else "")
    else:
        kind = None
        word, detail = _word_without_reason(card, has_build and not note)
    parts = [part for part in wanted["parts"] if REASON_OF_KIND[part["kind"]] in enabled] if wanted else []
    return {"kind": kind, "word": word, "detail": detail, "note": note, "reasons": reasons, "parts": parts}


def is_for_build(answer: dict[str, Any]) -> bool:
    """If the lists show this item for the build. The switches of the two build reasons decide it."""
    return any(reason["name"] in BUILD_REASONS for reason in answer["reasons"])


def mark_over_game(card: dict[str, Any], answer: dict[str, Any]) -> str | None:
    """The mark on the slot of this item. "Worth a look" is for the stock of a shop only, or the bag fills with gold lines."""
    if card["place"] == "equipped":
        return None
    is_shown = bool(answer["reasons"]) if card["place"] in SHOP_PLACES else is_for_build(answer)
    return answer["kind"] if is_shown else None


def _word_without_reason(card: dict[str, Any], is_outside_build: bool) -> tuple[str, str]:
    if card["place"] == "trade":
        return ("You can pay" if card["affordable"] else "Not yet"), ""
    if card["place"] == "shop" and card["gear"] and is_outside_build:
        return "Skip", "Not in your build"
    return card["rollWord"], f"You own {card['owned']}" if card["owned"] and tier(card) != HAVE else ""


def highlight_reasons(
    card: dict[str, Any], worn: Iterable[dict[str, Any]], wanted: dict[str, Any] | None, enabled: set[str]
) -> list[dict[str, str]]:
    """Why this card deserves attention. The overlay shows a card only for these reasons, and prints them."""
    worn = list(worn)
    found = {}
    perfect = level_best = rolls = 0
    if wanted and wanted["kind"]:
        found[REASON_OF_KIND[wanted["kind"]]] = (wanted["word"], wanted["detail"])
    if lower := min((item for item in worn if _is_higher_level(card, item)), key=lambda item: item["level"], default=None):
        found["higher-level"] = ("Higher item level", f"Level {card['level']}. You wear {lower['name']}, level {lower['level']}")
    if card["slot"] and card["effects"]:
        at_level = f"item level {card['level']}" if card["level"] else "its item level"
        perfect, rolls = count_words(card, PERFECT)
        level_best, _ = count_words(card, PERFECT, LEVEL_BEST)
        if perfect:
            found["perfect"] = (top_word(card, PERFECT), "The best that exists in the game")
        if level_best:
            found["level-best"] = (top_word(card, LEVEL_BEST), f"The best that {at_level} allows")
        if replaced := next((item for item in worn if is_better(card, item)), None):
            found["better"] = (f"Better than your {replaced['name']}", _comparison(replaced))
        if count_words(card, PERFECT, LEVEL_BEST, HIGH)[0]:
            found["high"] = ("High roll", f"Close to the best that {at_level} allows")
        if card["rarity"] == "legendary":
            found["legendary"] = ("Legendary", "")
        found["enchanted"] = ("New gear", "It has an enchantment")
    names = [name for name in REASONS if name in found and name in enabled]
    if "perfect" in names and "level-best" in names and perfect == level_best:
        names.remove("level-best")
    if "high" in names and {"perfect", "level-best"} & set(names):
        names.remove("high")
    if len(names) > 1 and "enchanted" in names:
        names.remove("enchanted")
    on_every_roll = {name for name, count in (("perfect", perfect), ("level-best", level_best)) if count and count == rolls}
    return [
        {"name": name, "word": found[name][0], "detail": found[name][1], "onEveryRoll": name in on_every_roll} for name in names
    ]


def is_better(card: dict[str, Any], worn: dict[str, Any]) -> bool:
    """Every enchantment of the worn item, none lower, and one higher or extra. Anything unclear is not better."""
    if card["key"] == worn["key"] or worn["exalted"] or not _is_same_kind(card, worn):
        return False
    new, old = _by_key(card), _by_key(worn)
    if new is None or old is None or not old.keys() <= new.keys():
        return False
    extra = [new[key] for key in new.keys() - old.keys()]
    if any(effect["bad"] for effect in extra):
        return False
    changes = [_change(new[key], effect) for key, effect in old.items()]
    if any(change is None or change < 0 for change in changes):
        return False
    return bool(extra) or any(changes)


def _is_same_kind(card: dict[str, Any], worn: dict[str, Any]) -> bool:
    return card["slot"] is not None and card["slot"] == worn["slot"] and (card["slot"] != "weapon" or card["type"] == worn["type"])


def _is_higher_level(card: dict[str, Any], worn: dict[str, Any]) -> bool:
    return _is_same_kind(card, worn) and (card["level"] or 0) > (worn["level"] or 0) > 0


def _by_key(card: dict[str, Any]) -> dict[str, dict[str, Any]] | None:
    if not all(effect["readable"] for effect in card["effects"]):
        return None
    effects = {effect["key"]: effect for effect in card["effects"]}
    return effects if len(effects) == len(card["effects"]) else None


def _change(new: dict[str, Any], old: dict[str, Any]) -> float | None:
    if new["fixed"] and old["fixed"]:
        return 0 if new["text"] == old["text"] else None
    if new["range"] != old["range"] or new["score"] is None or old["score"] is None:
        return None
    return new["score"] - old["score"]


def _comparison(worn: dict[str, Any]) -> str:
    effects = ", ".join(effect["text"] for effect in worn["effects"]) or "no enchantments"
    return f"You wear: {effects}. Only the enchantments are compared, not armour or damage."
