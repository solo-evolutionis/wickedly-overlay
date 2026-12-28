from __future__ import annotations

import re


RANGE_PATTERN = re.compile(r"\((-?\d+(?:\.\d+)?)%?\s*-\s*(-?\d+(?:\.\d+)?)%?\)")
NUMBER_PATTERN = re.compile(r"(?<![A-Za-z])-?\d+(?:\.\d+)?")
UNRESOLVED_PLACEHOLDER_PATTERN = re.compile(r"\{\d+\}%?")
TRAILING_MODIFIER_SUFFIX_PATTERN = re.compile(r"Modifier[A-Z]+$")
WHITESPACE_PATTERN = re.compile(r"\s+")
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
FIXED_ENCHANTMENT_TEMPLATES = {
    "block disabled",
    "drain focus in combat",
    "drain health in combat",
    "drain health while tainted",
    "drains focus in the area",
    "durability halved",
    "enemies regenerate health",
    "execute infected low health enemies on damage dealt",
    "experience loss on damage taken",
    "experience loss on death",
    "focus drains continuously",
    "focus halved",
    "focus regeneration",
    "gain bleed infusion",
    "gain fire infusion",
    "gain ice infusion",
    "gain lightning infusion",
    "gain momentum while moving",
    "gain plague infusion",
    "gold loss on death",
    "has lifesteal",
    "health drains continuously",
    "health regeneration",
    "heavy roll only",
    "no focus",
    "no healing over time",
    "parry disabled",
    "reduces healing in the area",
    "reduces overall speed in the area",
    "refill focus on backstab",
    "refill stamina on parry",
    "refill stamina on staggering an enemy",
    "regenerates health over time",
    "resurrect upon death",
    "running will not decrease stamina",
    "spend health if there is not enough focus available",
    "stamina loss on damage taken",
    "swap max health and max focus",
    "unrepairable",
}


def canonical_modifier_ref(raw_name: str) -> str:
    value = str(raw_name or "").strip()
    if not value:
        return ""
    return TRAILING_MODIFIER_SUFFIX_PATTERN.sub("", value)


def split_facet_effects(text: str) -> list[dict[str, str]]:
    return [{"text": line} for line in (part.strip() for part in str(text or "").splitlines()) if line]


def normalize_modifier_text(text: str) -> str:
    return WHITESPACE_PATTERN.sub(" ", str(text or "").strip().lower())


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


def is_fixed_modifier(subtype: str) -> bool:
    return subtype in {"facet", "gem", "equipment-rune", "utility-rune"}


def is_effectively_fixed_modifier(
    subtype: str,
    *,
    text: str = "",
    value_kind: str = "",
) -> bool:
    if is_fixed_modifier(subtype):
        return True
    if subtype != "enchantment":
        return False
    normalized_text = normalize_modifier_text(text)
    if not normalized_text:
        return False
    if UNRESOLVED_PLACEHOLDER_PATTERN.search(normalized_text) or NUMBER_PATTERN.search(normalized_text):
        return False
    if str(value_kind or "").strip().lower() == "boolean":
        return True
    return normalized_text in FIXED_ENCHANTMENT_TEMPLATES
