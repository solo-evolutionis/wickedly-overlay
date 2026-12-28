from __future__ import annotations

from app.wicked_app.modifier_metadata import (
    classify_modifier_subtype,
    infer_polarity,
    infer_value_kind,
    parse_value_range,
)


def test_parse_value_range_extracts_percent_and_flat_ranges():
    assert parse_value_range("Damage increased by (3% - 10%)") == {"min": 3.0, "max": 10.0}
    assert parse_value_range("Gain (5 - 15) Focus on Block") == {"min": 5.0, "max": 15.0}
    assert parse_value_range("Gain 0.38 Focus Regeneration") == {"min": 0.38, "max": 0.38}
    assert parse_value_range("Physical Damage increased by {0}") is None
    assert parse_value_range("Physical Damage increased by {0}%") is None
    assert parse_value_range("Running will not decrease Stamina") is None


def test_parse_value_range_keeps_unresolved_templates_conservative():
    assert parse_value_range("Attack Speed increased by {0}") is None


def test_infer_value_kind_from_template_text():
    assert infer_value_kind("Damage increased by (3% - 10%)") == "percent"
    assert infer_value_kind("+20% Physical Damage for 60 seconds") == "percent"
    assert infer_value_kind("Gain (5 - 15) Focus on Block") == "flat"
    assert infer_value_kind("Running will not decrease Stamina") == "boolean"
    assert infer_value_kind("Gain Taint for 15 seconds") == "duration"


def test_infer_polarity_from_template_text():
    assert infer_polarity("Damage increased by (3% - 10%)") == "positive"
    assert infer_polarity("Damage Resistance reduced by (10% - 15%)") == "negative"
    assert infer_polarity("Attack Speed increased by 10% and Damage reduced by 10%") == "tradeoff"
    assert infer_polarity("Spend Health instead of Focus") == "unknown"


def test_classify_modifier_subtype():
    assert classify_modifier_subtype(raw_name="agile", template="Agile") == "facet"
    assert classify_modifier_subtype(
        raw_name="physicalDamageIncreasedModifierA",
        template="Damage increased by {0}",
    ) == "enchantment"
    assert classify_modifier_subtype(
        raw_name="runeSpinSlash",
        template="Spin Slash",
        unity_class="HeroRuneDataAsset",
    ) == "equipment-rune"
    assert classify_modifier_subtype(
        raw_name="clearFang",
        template="Focus Gain increased by 10%",
        category_slug="gems",
    ) == "gem"
