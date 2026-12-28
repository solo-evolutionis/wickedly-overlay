from __future__ import annotations

import re
from typing import Any


NUMERIC_PATTERN = re.compile(r"^-?\d+(?:\.\d+)?$")


def _build_modifier_display(modifier: dict[str, Any]) -> dict[str, Any]:
    value_kind = str(modifier.get("valueKind") or "").strip().lower() or None
    limits = _build_range_display(modifier.get("range"), value_kind)
    current_value = _current_numeric_value(modifier)
    value_text = _first_text(modifier.get("value_text"))
    if current_value is None and (current_value := _quality_range_value(modifier, limits)) is not None:
        value_text = _format_numeric(current_value, value_kind)

    status, display_text = "decoded", ""
    if current_value is not None:
        display_text = value_text or _format_numeric(current_value, value_kind)
        if limits and limits["min"] != limits["max"]:
            display_text = f"{display_text} (range {limits['displayText']})"
    elif quality_text := value_text or _quality_display_text(modifier.get("qualityNormalized")):
        status, display_text = "decoded_quality", quality_text
    elif base_value_text := _first_text(modifier.get("baseValueText")):
        status, display_text = "owned_roll_not_decoded", base_value_text
    elif limits or modifier.get("fixed") is not True:
        status = "owned_roll_not_decoded"
    return {
        "status": status,
        "fixed": modifier.get("fixed") is True,
        "currentValue": current_value,
        "range": limits,
        "displayText": display_text,
    }


def _build_range_display(range_value: Any, value_kind: str | None) -> dict[str, Any] | None:
    if not isinstance(range_value, dict):
        return None
    minimum, maximum = _parse_numeric(range_value.get("min")), _parse_numeric(range_value.get("max"))
    if minimum is None or maximum is None:
        return None
    shown = [_format_numeric(value, value_kind) for value in (minimum, maximum)]
    return {"min": minimum, "max": maximum, "displayText": shown[0] if minimum == maximum else "-".join(shown)}


def _current_numeric_value(modifier: dict[str, Any]) -> float | None:
    if modifier.get("decodeStatus") == "owned_roll_not_decoded":
        return None
    return _parse_numeric(modifier.get("currentValue"))


def _quality_range_value(modifier: dict[str, Any], limits: dict[str, Any] | None) -> float | None:
    quality = _parse_numeric(modifier.get("qualityNormalized"))
    if quality is None or limits is None or limits["min"] == limits["max"]:
        return None
    quality_direction = str(modifier.get("qualityDirection") or "").strip().lower()
    return _rounded_quality_range_value(limits["min"], limits["max"], quality, quality_direction)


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
