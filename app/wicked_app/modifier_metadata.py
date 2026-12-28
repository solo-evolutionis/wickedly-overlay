from __future__ import annotations

import re


RANGE_PATTERN = re.compile(r"\((-?\d+(?:\.\d+)?)%?\s*-\s*(-?\d+(?:\.\d+)?)%?\)")
NUMBER_PATTERN = re.compile(r"(?<![A-Za-z])-?\d+(?:\.\d+)?")
UNRESOLVED_PLACEHOLDER_PATTERN = re.compile(r"\{\d+\}%?")
FACET_NAMES = {
    "agile",
    "blunt",
    "bulky",
    "clumsy",
    "dense",
    "durable",
    "festering",
    "fireproof",
    "flaming",
    "frantic",
    "frigid",
    "frostwoven",
    "heavy",
    "indestructible",
    "insulated",
    "keen",
    "meditative",
    "mundane",
    "mystic",
    "nimble",
    "purified",
    "quick",
    "rapid",
    "razor",
    "reliable",
    "ritualistic",
    "sharp",
    "stable",
    "voltaic",
}


def parse_value_range(text: str) -> dict[str, float] | None:
    value = str(text or "")
    if UNRESOLVED_PLACEHOLDER_PATTERN.search(value):
        return None
    range_match = RANGE_PATTERN.search(value)
    if range_match:
        return {"min": float(range_match.group(1)), "max": float(range_match.group(2))}
    numbers = NUMBER_PATTERN.findall(value)
    if len(numbers) == 1 and any(marker in value.lower() for marker in ("increased", "reduced", "gain", "lose")):
        number = float(numbers[0])
        return {"min": number, "max": number}
    return None


def infer_value_kind(text: str) -> str:
    value = str(text or "").lower()
    if "%" in value:
        return "percent"
    if "seconds" in value:
        return "duration"
    if any(marker in value for marker in ("disabled", "indestructible", "will not", "instead of")):
        return "boolean"
    if NUMBER_PATTERN.search(value):
        return "flat"
    return "unknown"


def infer_polarity(text: str) -> str:
    value = str(text or "").lower()
    positive = any(marker in value for marker in ("increased", "gain", "not decrease", "indestructible"))
    negative = any(marker in value for marker in ("reduced", "decreased", "lose", "drain", "disabled"))
    if positive and negative:
        return "tradeoff"
    if positive:
        return "positive"
    if negative:
        return "negative"
    return "unknown"


def classify_modifier_subtype(
    *,
    raw_name: str = "",
    template: str = "",
    unity_class: str = "",
    category_slug: str | None = None,
    description_id: str = "",
) -> str:
    raw = str(raw_name or "").strip()
    normalized_raw = re.sub(r"[^a-z0-9]+", "", raw.lower())
    normalized_template = re.sub(r"[^a-z0-9]+", "", str(template or "").lower())
    class_name = str(unity_class or "")
    category = str(category_slug or "")
    localization_id = str(description_id or "").lower()
    if category == "gems" or "gem" in class_name.lower():
        return "gem"
    if "rune" in class_name.lower() or normalized_raw.startswith("rune"):
        return "equipment-rune"
    if localization_id.startswith("keywords.facets.") or localization_id.startswith("traits."):
        return "facet"
    if normalized_raw in FACET_NAMES and normalized_template in FACET_NAMES:
        return "facet"
    if normalized_raw in FACET_NAMES and "modifier" not in normalized_raw:
        return "facet"
    return "enchantment"
