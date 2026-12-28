from __future__ import annotations

from pathlib import Path

from app.wicked_app.unity_catalogue import (
    clean_localized_template,
    normalize_unity_enchantment_record,
    normalize_unity_item_record,
    normalize_unity_modifier_record,
)


def test_clean_localized_template_removes_game_markup_but_keeps_placeholders():
    template = "[StatPhysicalDamage] [!sPhysical]<b>Physical Damage</b>[/s] increased by {0}"

    assert clean_localized_template(template) == "Physical Damage increased by {0}"


def test_normalize_unity_item_record_resolves_localized_fields_and_icon_path(tmp_path):
    messages = {
        101: {
            "Id": "items.gear.weapons.1Handed.axes.boarskinTusk.Name",
            "English": "Boarskin Tusk",
        },
        102: {
            "Id": "items.gear.weapons.1Handed.axes.boarskinTusk.Description",
            "English": "Favored by the Boarskin clan.",
        },
    }
    tree = {
        "m_Name": "boarskinTusk",
        "AssetGuid": {"Value": 982731936155127218},
        "ItemNameMsg": {"m_PathID": 101},
        "ItemIcon": {"m_PathID": 201},
        "DescriptionData": {"Description": {"m_PathID": 102}},
    }

    item = normalize_unity_item_record(
        tree,
        script_class="WeaponStaticDataAsset",
        messages=messages,
        icon_path="assets/catalogue/boarskin-tusk.png",
        source=Path("qdb.bundle"),
        source_identity="unity:test",
    )

    assert item["catalogue_id"] == "local:item:boarskin-tusk"
    assert item["record_type"] == "item"
    assert item["display_name"] == "Boarskin Tusk"
    assert item["category_slug"] == "weapons"
    assert item["subcategory"] == "1Handed / axes"
    assert item["image_path"] == "assets/catalogue/boarskin-tusk.png"
    assert item["raw_identifiers"] == [
        "boarskinTusk",
        "boarskin-tusk",
        "items.gear.weapons.1Handed.axes.boarskinTusk.Name",
        "items.gear.weapons.1Handed.axes.boarskinTusk.Description",
        "assetGuid:982731936155127218",
    ]
    assert item["modifier_data"]["description"] == "Favored by the Boarskin clan."
    assert item["source_metadata"]["source"] == "unity-qdb"


def test_normalize_unity_item_record_keeps_related_armament_identifiers():
    item = normalize_unity_item_record(
        {
            "m_Name": "boarskinTusk",
            "AssetGuid": {"Value": 982731936155127218},
            "ItemNameMsg": {"m_PathID": 101},
            "DescriptionData": {"Description": {"m_PathID": 102}},
        },
        script_class="WeaponStaticDataAsset",
        messages={
            101: {
                "Id": "items.gear.weapons.1Handed.axes.boarskinTusk.Name",
                "English": "Boarskin Tusk",
            },
            102: {
                "Id": "items.gear.weapons.1Handed.axes.boarskinTusk.Description",
                "English": "Favored by the Boarskin clan.",
            },
        },
        icon_path="assets/catalogue/boarskin-tusk.png",
        related_asset_guids={
            "armamentAssetGuid": "11",
            "actionSelectionAssetGuid": "22",
            "colliderAssetGuid": "33",
        },
        source=Path("qdb.bundle"),
        source_identity="unity:test",
    )

    assert item is not None
    assert item["source_metadata"]["identifiers"] == [
        "actionSelectionAssetGuid:22",
        "armamentAssetGuid:11",
        "colliderAssetGuid:33",
    ]


def test_normalize_unity_item_record_emits_rune_catalogue_row_for_hero_rune_assets(tmp_path):
    messages = {
        101: {
            "Id": "items.runes.lightningFlash.Name",
            "English": "Lightning Flash",
        },
        102: {
            "Id": "items.runes.lightningFlash.Description",
            "English": "Slot this Rune into a Wand or a Staff to gain the Lightning Flash Rune Attack.",
        },
    }
    tree = {
        "m_Name": "lightningFlash",
        "AssetGuid": {"Value": 551},
        "ItemNameMsg": {"m_PathID": 101},
        "DescriptionData": {"Description": {"m_PathID": 102}},
    }

    item = normalize_unity_item_record(
        tree,
        script_class="HeroRuneDataAsset",
        messages=messages,
        icon_path="assets/catalogue/lightning-flash.png",
        source=Path("qdb.bundle"),
        source_identity="unity:test",
    )

    assert item["catalogue_id"] == "local:item:lightning-flash"
    assert item["record_type"] == "rune"
    assert item["display_name"] == "Lightning Flash"
    assert item["category_slug"] == "runes"
    assert item["image_path"] == "assets/catalogue/lightning-flash.png"
    assert item["raw_identifiers"] == [
        "lightningFlash",
        "lightning-flash",
        "items.runes.lightningFlash.Name",
        "items.runes.lightningFlash.Description",
        "assetGuid:551",
    ]
    assert item["modifier_data"]["description"].startswith("Slot this Rune into")
    assert item["modifier_data"]["modifierSubtype"] == "equipment-rune"
    assert item["modifier_data"]["fixed"] is True


def test_normalize_unity_item_record_maps_missing_local_item_classes_to_existing_categories(tmp_path):
    cases = [
        (
            "SeedItemDataAsset",
            "items.farming.seeds.firebrandBerriesSeeds.Name",
            "Firebrand Berries Seeds",
            "items.farming.seeds.firebrandBerriesSeeds.Description",
            "ingredients",
        ),
        (
            "ThrowableItemDataAsset",
            "items.projectiles.flasks.stormflask.Name",
            "Stormflask",
            "items.projectiles.flasks.stormflask.Description",
            "throwable-items",
        ),
        (
            "EquipmentManipulationItemDataAsset",
            "items.currency.radiantEmber.Name",
            "Radiant Ember",
            "items.currency.radiantEmber.Description",
            "embers",
        ),
        (
            "WateringCanToolItemDataAsset",
            "items.tools.wateringCans.copperWateringCan.Name",
            "Copper Watering Can",
            "items.tools.wateringCans.copperWateringCan.Description",
            "tools",
        ),
    ]

    for script_class, name_id, display_name, description_id, expected_category in cases:
        item = normalize_unity_item_record(
            {
                "m_Name": display_name.replace(" ", "")[:1].lower() + display_name.replace(" ", "")[1:],
                "AssetGuid": {"Value": 999},
                "ItemNameMsg": {"m_PathID": 101},
                "DescriptionData": {"Description": {"m_PathID": 102}},
            },
            script_class=script_class,
            messages={
                101: {"Id": name_id, "English": display_name},
                102: {"Id": description_id, "English": f"{display_name} description."},
            },
            icon_path=f"assets/catalogue/{display_name.lower().replace(' ', '-')}.png",
            source=Path("qdb.bundle"),
            source_identity="unity:test",
        )

        assert item["record_type"] == "item"
        assert item["category_slug"] == expected_category


def test_normalize_unity_modifier_record_builds_selectable_enhancement():
    messages = {
        301: {
            "Id": "enchantments.physicalDamageIncreased.Description",
            "English": "[StatPhysicalDamage] [!sPhysical]Physical Damage[/s] increased by {0}",
        }
    }
    tree = {
        "m_Name": "physicalDamageIncreasedModifierA",
        "AssetGuid": {"Value": 123},
        "DescriptionData": {"Description": {"m_PathID": 301}},
    }

    item = normalize_unity_modifier_record(
        tree,
        script_class="ModifierDataAsset",
        messages=messages,
        source=Path("qdb.bundle"),
        source_identity="unity:test",
    )

    assert item["catalogue_id"] == "local:modifier:physical-damage-increased-modifier-a"
    assert item["record_type"] == "enhancement"
    assert item["display_name"] == "Physical Damage increased by {0}"
    assert item["category_slug"] == "enchantments"
    assert "physicalDamageIncreasedModifierA" in item["raw_identifiers"]
    assert "enchantments.physicalDamageIncreased.Description" in item["raw_identifiers"]
    assert item["modifier_data"]["template"] == "Physical Damage increased by {0}"
    assert item["modifier_data"]["linkedEnchantmentRefs"] == ["physicalDamageIncreased"]
    assert item["modifier_data"]["facetEffects"] == []
    assert item["modifier_data"]["displayStatus"] == "catalogue_template_decoded"


def test_normalize_unity_modifier_record_adds_range_and_subtype_metadata():
    messages = {
        7: {
            "Id": "enchantments.physicalDamageIncreased.Description",
            "English": "Physical Damage increased by (3% - 10%)",
        }
    }
    tree = {
        "m_Name": "physicalDamageIncreasedModifierA",
        "DescriptionData": {"Description": {"m_PathID": 7}},
        "AssetGuid": {"Value": 1559287613257208805},
    }

    record = normalize_unity_modifier_record(
        tree,
        script_class="ModifierDataAsset",
        messages=messages,
        source=Path("qdb.bundle"),
        source_identity="unity-qdb:test",
    )

    assert record is not None
    assert record["record_type"] == "enhancement"
    assert record["category_slug"] == "enchantments"
    assert record["modifier_data"]["modifierSubtype"] == "enchantment"
    assert record["modifier_data"]["range"] == {"min": 3.0, "max": 10.0}
    assert record["modifier_data"]["valueKind"] == "percent"
    assert record["modifier_data"]["polarity"] == "positive"
    assert record["modifier_data"]["fixed"] is False


def test_normalize_unity_modifier_record_classifies_known_facet():
    messages = {
        3: {
            "Id": "traits.agile.Description",
            "English": "Stamina Regen increased\nFocus Gain reduced",
        }
    }
    tree = {
        "m_Name": "Agile",
        "DescriptionData": {"Description": {"m_PathID": 3}},
        "AssetGuid": {"Value": 111},
    }

    record = normalize_unity_modifier_record(
        tree,
        script_class="ModifierDataAsset",
        messages=messages,
        source=Path("qdb.bundle"),
        source_identity="unity-qdb:test",
    )

    assert record is not None
    assert record["category_slug"] == "facets"
    assert record["modifier_data"]["modifierSubtype"] == "facet"
    assert record["modifier_data"]["fixed"] is True
    assert record["modifier_data"]["facetEffects"] == [
        {"text": "Stamina Regen increased"},
        {"text": "Focus Gain reduced"},
    ]
    assert record["modifier_data"]["linkedEnchantmentRefs"] == ["Agile"]


def test_normalize_unity_modifier_record_classifies_keyword_facet_name_ref():
    messages = {
        3: {
            "Id": "keywords.facets.staminaRegenIncreased1.Name",
            "English": "Agile",
        }
    }
    tree = {
        "m_Name": "staminaRegenIncreased1ModifierA",
        "DescriptionData": {"Description": {"m_PathID": 3}},
        "AssetGuid": {"Value": 363249556127563069},
    }

    record = normalize_unity_modifier_record(
        tree,
        script_class="ModifierDataAsset",
        messages=messages,
        source=Path("qdb.bundle"),
        source_identity="unity-qdb:test",
    )

    assert record is not None
    assert record["display_name"] == "Agile"
    assert record["category_slug"] == "facets"
    assert record["modifier_data"]["modifierSubtype"] == "facet"
    assert record["modifier_data"]["fixed"] is True
    assert record["modifier_data"]["linkedEnchantmentRefs"] == ["staminaRegenIncreased1"]


def test_normalize_unity_modifier_record_keeps_relation_metadata():
    messages = {
        7: {
            "Id": "enchantments.physicalDamageIncreased.Description",
            "English": "Physical Damage increased by (3% - 10%)",
        }
    }
    tree = {
        "m_Name": "physicalDamageIncreasedModifierA",
        "DescriptionData": {"Description": {"m_PathID": 7}},
        "AssetGuid": {"Value": 1559287613257208805},
    }

    record = normalize_unity_modifier_record(
        tree,
        script_class="ModifierDataAsset",
        messages=messages,
        relation_metadata={
            "hudIconPathId": -8629548759456904765,
            "hudIconName": "uiBuffBlade",
            "keywordAssetPathIds": [4658543459413589638],
            "keywordAssetNames": ["armorIncreased2"],
            "viewPathId": -2199254480340835037,
        },
        source=Path("qdb.bundle"),
        source_identity="unity-qdb:test",
    )

    assert record is not None
    assert record["modifier_data"]["hudIconPathId"] == -8629548759456904765
    assert record["modifier_data"]["hudIconName"] == "uiBuffBlade"
    assert record["modifier_data"]["keywordAssetPathIds"] == [4658543459413589638]
    assert record["modifier_data"]["keywordAssetNames"] == ["armorIncreased2"]
    assert record["modifier_data"]["viewPathId"] == -2199254480340835037


def test_normalize_unity_enchantment_record_builds_hidden_save_ref():
    item = normalize_unity_enchantment_record(
        {
            "m_Name": "physicalDamageIncreased",
            "AssetGuid": {"Value": 456},
        },
        script_class="EnchantmentDataAsset",
        source=Path("qdb.bundle"),
        source_identity="unity:test",
    )

    assert item["catalogue_id"] == "local:enchantment:physical-damage-increased"
    assert item["record_type"] == "enchantment-ref"
    assert item["display_name"] == "Physical Damage Increased"
    assert item["raw_identifiers"] == ["physicalDamageIncreased", "physical-damage-increased", "assetGuid:456"]
    assert item["modifier_data"]["enchantmentId"] == "physicalDamageIncreased"


def test_normalize_unity_enchantment_record_keeps_icon_and_hidden_metadata():
    item = normalize_unity_enchantment_record(
        {
            "m_Name": "coldDamageOnBlock",
            "AssetGuid": {"Value": 789},
        },
        script_class="EnchantmentDataAsset",
        relation_metadata={
            "iconPathId": 5981206704312832700,
            "iconName": "uiHudProgressColdIcon",
            "hidden": True,
        },
        source=Path("qdb.bundle"),
        source_identity="unity:test",
    )

    assert item["modifier_data"]["iconPathId"] == 5981206704312832700
    assert item["modifier_data"]["iconName"] == "uiHudProgressColdIcon"
    assert item["modifier_data"]["hidden"] is True


def test_items_with_the_same_name_stay_separate():
    from app.wicked_app.unity_catalogue import _keep_same_name_record_separate

    first = {"catalogue_id": "local:item:cerim-leggings"}
    second = {"catalogue_id": "local:item:cerim-leggings"}

    _keep_same_name_record_separate(first, "11", set())
    _keep_same_name_record_separate(second, "22", {"local:item:cerim-leggings"})

    assert first["catalogue_id"] == "local:item:cerim-leggings"
    assert second["catalogue_id"] == "local:item:cerim-leggings-22"
