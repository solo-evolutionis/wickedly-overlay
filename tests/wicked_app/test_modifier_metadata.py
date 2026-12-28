from __future__ import annotations

from app.wicked_app.modifier_metadata import (
    canonical_modifier_ref,
    classify_modifier_subtype,
    infer_polarity,
    infer_value_kind,
    is_effectively_fixed_modifier,
    is_fixed_modifier,
    normalize_modifier_text,
    parse_value_range,
    split_facet_effects,
)


def test_parse_value_range_extracts_percent_and_flat_ranges():
    assert parse_value_range("Damage increased by (3% - 10%)") == {"min": 3.0, "max": 10.0}
    assert parse_value_range("Gain (5 - 15) Focus on Block") == {"min": 5.0, "max": 15.0}
    assert parse_value_range("Gain 0.38 Focus Regeneration") == {"min": 0.38, "max": 0.38}
    assert parse_value_range("Physical Damage increased by {0}") is None
    assert parse_value_range("Physical Damage increased by {0}%") is None
    assert parse_value_range("Running will not decrease Stamina") is None


def test_canonical_modifier_ref_strips_trailing_modifier_suffixes_only():
    assert canonical_modifier_ref("staminaRegenIncreased1ModifierA") == "staminaRegenIncreased1"
    assert canonical_modifier_ref("staminaRegenIncreased1") == "staminaRegenIncreased1"


def test_parse_value_range_keeps_unresolved_templates_conservative():
    assert parse_value_range("Attack Speed increased by {0}") is None


def test_split_facet_effects_preserves_each_tooltip_line_in_order():
    assert split_facet_effects("Stamina Regen increased\nFocus Gain reduced") == [
        {"text": "Stamina Regen increased"},
        {"text": "Focus Gain reduced"},
    ]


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


def test_classify_modifier_subtype_and_fixed_state():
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
    assert is_fixed_modifier("facet") is True
    assert is_fixed_modifier("gem") is True
    assert is_fixed_modifier("enchantment") is False


def test_effective_fixed_modifier_handles_safe_discrete_enchantments_conservatively():
    assert normalize_modifier_text("  Gain   Lightning Infusion  ") == "gain lightning infusion"
    assert is_effectively_fixed_modifier("enchantment", text="Block disabled", value_kind="boolean") is True
    assert is_effectively_fixed_modifier("enchantment", text="Drain Health in Combat", value_kind="unknown") is True
    assert is_effectively_fixed_modifier("enchantment", text="Gain Lightning Infusion", value_kind="unknown") is True
    assert is_effectively_fixed_modifier("enchantment", text="Heavy Roll only", value_kind="unknown") is True
    assert is_effectively_fixed_modifier("enchantment", text="All Enchantment Effects increased by", value_kind="unknown") is False
    assert is_effectively_fixed_modifier(
        "enchantment",
        text="Become Invisible for Seconds while Crouching",
        value_kind="duration",
    ) is False
    assert is_effectively_fixed_modifier(
        "enchantment",
        text="Chance to Gain Copper on Damage Dealt",
        value_kind="unknown",
    ) is False
