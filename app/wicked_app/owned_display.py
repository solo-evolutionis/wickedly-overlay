from __future__ import annotations

import re
from typing import Any


DISPLAY_LABELS = {
    "owned_roll_not_decoded": "Owned roll not decoded yet",
    "catalogue_range_not_decoded": "Catalogue range not decoded yet",
    "item_level_not_decoded": "Item level not decoded yet",
    "item_state_not_decoded": "Item state not decoded yet",
    "stats_not_decoded": "Stats not decoded yet",
}

ITEM_STATE_DISPLAY = {
    "common": {"displayText": "Common", "tone": "neutral"},
    "magical": {"displayText": "Magical", "tone": "blue"},
    "plagued": {"displayText": "Plagued", "tone": "red"},
    "legendary": {"displayText": "Legendary", "tone": "gold"},
}

ITEM_STATE_ALIASES = {
    "normal": "common",
    "rare": "magical",
    "enchanted": "magical",
    "cursed": "plagued",
    "corrupted": "plagued",
    "unique": "legendary",
}

NUMERIC_PATTERN = re.compile(r"^-?\d+(?:\.\d+)?$")


def build_owned_item_display(item: dict[str, Any]) -> dict[str, Any]:
    modifiers = item.get("modifier_rolls") if isinstance(item.get("modifier_rolls"), list) else []
    return {
        "itemState": _build_item_state(item),
        "itemLevel": _build_item_level(item),
        "stats": _build_stats(item),
        "modifierRolls": [modifier for modifier in modifiers if isinstance(modifier, dict)],
        "modifiers": [_build_modifier_display(modifier) for modifier in modifiers if isinstance(modifier, dict)],
    }


def _build_item_state(item: dict[str, Any]) -> dict[str, Any]:
    raw_fields = item.get("raw_fields") if isinstance(item.get("raw_fields"), dict) else {}
    state_value = _decoded_field_value(_first_present(item, raw_fields, "itemState", "item_state", "state"))
    normalized = ITEM_STATE_ALIASES.get(str(state_value or "").strip().lower(), str(state_value or "").strip().lower())
    decoded = ITEM_STATE_DISPLAY.get(normalized)
    if decoded:
        return {
            "status": "decoded",
            "kind": normalized,
            "displayText": decoded["displayText"],
            "tone": decoded["tone"],
        }
    return {
        "status": "item_state_not_decoded",
        "kind": None,
        "displayText": DISPLAY_LABELS["item_state_not_decoded"],
        "tone": None,
    }


def _build_item_level(item: dict[str, Any]) -> dict[str, Any]:
    raw_fields = item.get("raw_fields") if isinstance(item.get("raw_fields"), dict) else {}
    level_value = _decoded_field_value(_first_present(item, raw_fields, "itemLevel", "item_level", "level"))
    numeric_level = _parse_numeric(level_value)
    if numeric_level is not None:
        integer_level = int(numeric_level)
        return {
            "status": "decoded",
            "value": integer_level if numeric_level.is_integer() else numeric_level,
            "displayText": f"Item Level {integer_level}" if numeric_level.is_integer() else f"Item Level {numeric_level}",
        }
    return {
        "status": "item_level_not_decoded",
        "value": None,
        "displayText": DISPLAY_LABELS["item_level_not_decoded"],
    }


def _build_stats(item: dict[str, Any]) -> dict[str, Any]:
    raw_fields = item.get("raw_fields") if isinstance(item.get("raw_fields"), dict) else {}
    raw_stats = _first_present(item, raw_fields, "stats")
    stats_value = _decoded_field_value(raw_stats, value_key="values")
    if isinstance(raw_stats, dict) and str(raw_stats.get("status") or "").lower() == "decoded":
        return {
            "status": "decoded",
            "values": stats_value if stats_value is not None else {},
            "displayText": None,
        }
    has_stats = bool(stats_value) if isinstance(stats_value, (dict, list, tuple)) else False
    if has_stats:
        return {
            "status": "decoded",
            "values": stats_value,
            "displayText": None,
        }
    return {
        "status": "stats_not_decoded",
        "values": None,
        "displayText": DISPLAY_LABELS["stats_not_decoded"],
    }


def _decoded_field_value(value: Any, *, value_key: str = "value") -> Any:
    if isinstance(value, dict) and str(value.get("status") or "").lower() == "decoded":
        return value.get(value_key, value.get("value"))
    return value


def _build_modifier_display(modifier: dict[str, Any]) -> dict[str, Any]:
    modifier_subtype = str(modifier.get("modifierSubtype") or "").strip().lower() or None
    value_kind = str(modifier.get("valueKind") or "").strip().lower() or None
    range_payload = _build_range_display(modifier.get("range"), value_kind)
    current_value = _current_numeric_value(modifier)
    computed_from_quality = False
    if current_value is None:
        current_value = _quality_range_value(modifier, range_payload)
        computed_from_quality = current_value is not None
    facet_effects = modifier.get("facetEffects") if isinstance(modifier.get("facetEffects"), list) else []
    fixed = modifier.get("fixed") is True or modifier_subtype in {"facet", "gem", "equipment-rune", "utility-rune"}
    label = _first_text(
        modifier.get("value_text"),
        modifier.get("display_name"),
        modifier.get("display_name"),
        modifier.get("template"),
        modifier.get("name"),
    )

    if modifier_subtype == "facet":
        return {
            "status": "decoded",
            "modifierSubtype": "facet",
            "fixed": True,
            "currentValue": None,
            "range": None,
            "facetEffects": facet_effects,
            "displayText": label or modifier.get("display_name") or modifier.get("template") or "Facet",
        }

    if current_value is not None:
        current_text = (
            _format_numeric(current_value, value_kind)
            if computed_from_quality
            else _first_text(modifier.get("value_text")) or _format_numeric(current_value, value_kind)
        )
        display_text = current_text
        if range_payload["status"] == "decoded" and range_payload["min"] != range_payload["max"]:
            display_text = f"{current_text} (range {range_payload['displayText']})"
        status = "decoded"
    else:
        quality_text = _first_text(modifier.get("value_text")) or _quality_display_text(modifier.get("qualityNormalized"))
        if quality_text and quality_text.lower() != "unknown":
            status = "decoded_quality"
            display_text = quality_text
        elif base_value_text := _first_text(modifier.get("baseValueText")):
            status = "owned_roll_not_decoded"
            display_text = base_value_text
        elif fixed and range_payload["status"] != "decoded":
            status = "decoded"
            display_text = "Fixed effect"
        elif range_payload["status"] == "decoded":
            status = "owned_roll_not_decoded"
            display_text = (
                f"{DISPLAY_LABELS['owned_roll_not_decoded']}; catalogue range {range_payload['displayText']}"
            )
        else:
            status = "owned_roll_not_decoded"
            display_text = DISPLAY_LABELS["owned_roll_not_decoded"]

    return {
        "status": status,
        "modifierSubtype": modifier_subtype or "enchantment",
        "fixed": fixed,
        "currentValue": current_value,
        "range": range_payload,
        "facetEffects": facet_effects,
        "displayText": display_text,
    }


def _build_range_display(range_value: Any, value_kind: str | None) -> dict[str, Any]:
    if isinstance(range_value, dict):
        minimum = _parse_numeric(range_value.get("min"))
        maximum = _parse_numeric(range_value.get("max"))
        if minimum is not None and maximum is not None:
            return {
                "status": "decoded",
                "min": minimum,
                "max": maximum,
                "displayText": _format_numeric(minimum, value_kind)
                if minimum == maximum
                else f"{_format_numeric(minimum, value_kind)}-{_format_numeric(maximum, value_kind)}",
            }
    return {
        "status": "catalogue_range_not_decoded",
        "min": None,
        "max": None,
        "displayText": DISPLAY_LABELS["catalogue_range_not_decoded"],
    }


def _current_numeric_value(modifier: dict[str, Any]) -> float | None:
    if str(modifier.get("decodeStatus") or "").strip().lower() == "owned_roll_not_decoded":
        return None
    fields = ["currentValue", "power", "value", "amount", "percent", "roll", "quality"]
    if modifier.get("qualityNormalized") is not None and modifier.get("currentValue") in {None, ""}:
        fields.remove("power")
    for field in fields:
        numeric_value = _parse_numeric(modifier.get(field))
        if numeric_value is not None:
            return numeric_value
    return None


def _quality_range_value(modifier: dict[str, Any], range_payload: dict[str, Any]) -> float | None:
    if not isinstance(range_payload.get("min"), float) or not isinstance(range_payload.get("max"), float):
        return None
    quality = _parse_numeric(modifier.get("qualityNormalized"))
    if quality is None:
        return None
    minimum = range_payload["min"]
    maximum = range_payload["max"]
    if minimum == maximum:
        return None
    quality_direction = str(modifier.get("qualityDirection") or "").strip().lower()
    return _rounded_quality_range_value(minimum, maximum, quality, quality_direction)


def _rounded_quality_range_value(
    minimum: float,
    maximum: float,
    quality: float,
    quality_direction: str,
) -> float:
    value = minimum + (maximum - minimum) * quality
    if quality_direction == "inverse":
        value = maximum - (maximum - minimum) * quality
    return float(int(value + 0.5))


def _quality_display_text(value: Any) -> str | None:
    quality = _parse_numeric(value)
    if quality is None:
        return None
    percent = quality * 100
    text = str(int(percent)) if percent.is_integer() else f"{percent:.2f}".rstrip("0").rstrip(".")
    return f"Quality {text}%"


def _parse_numeric(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        trimmed = value.strip()
        if trimmed.lower() == "unknown" or "{0}" in trimmed or not NUMERIC_PATTERN.fullmatch(trimmed):
            return None
        return float(trimmed)
    return None


def _format_numeric(value: float, value_kind: str | None) -> str:
    if value.is_integer():
        number = str(int(value))
    else:
        number = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{number}%" if value_kind == "percent" else number


def _first_present(primary: dict[str, Any], secondary: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in primary:
            return primary.get(key)
        if key in secondary:
            return secondary.get(key)
    return None


def _first_text(*values: Any) -> str | None:
    for value in values:
        if not isinstance(value, str):
            continue
        trimmed = value.strip()
        if not trimmed:
            continue
        if trimmed.lower() == "unknown" or "{0}" in trimmed:
            continue
        return trimmed
    return None
