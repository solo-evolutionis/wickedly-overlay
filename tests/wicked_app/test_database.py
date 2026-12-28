from __future__ import annotations

from collections import Counter
import json
import sqlite3

import pytest

from app.wicked_app.api import create_app
from app.wicked_app import database as database_module
from app.wicked_app.database import (
    catalogue_enchantment_modifier_bridge_index,
    rebuild_catalogue_enchantment_modifier_bridge,
    DEFAULT_CATEGORIES,
    connect_database,
    find_catalogue_id_for_identifier,
    find_catalogue_modifier_for_ref,
    initialize_database,
    search_owned_items,
    upsert_catalogue_item,
    upsert_owned_item,
)
from app.wicked_app.settings import AppSettings


def test_initialize_database_accepts_plain_sqlite_connection(tmp_path):
    connection = sqlite3.connect(tmp_path / "wicked.sqlite3")

    initialize_database(connection)

    assert connection.execute("select count(*) from item_categories").fetchone()[0] == len(DEFAULT_CATEGORIES)


def test_foreign_keys_are_enforced(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)

    with pytest.raises(sqlite3.IntegrityError):
        upsert_catalogue_item(
            connection,
            {
                "catalogue_id": "bad:missing-category",
                "record_type": "item",
                "display_name": "Bad Item",
                "category_slug": "missing-category",
                "raw_identifiers": ["bad_item"],
                "extraction_status": "raw-candidate",
            },
        )


def test_connect_database_sets_busy_timeout(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")

    assert connection.execute("pragma busy_timeout").fetchone()[0] == 30000


def test_upsert_catalogue_item_refreshes_mutable_fields(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    first = {
        "catalogue_id": "local:weapon",
        "record_type": "raw-local-candidate",
        "display_name": "Old Weapon",
        "category_slug": "weapons",
        "subcategory": "old-subcategory",
        "item_type": "old-type",
        "equipment_slot": "old-slot",
        "image_path": "old.png",
        "raw_identifiers": ["old_weapon"],
        "modifier_data": {"old": True},
        "source_metadata": {"source": "first"},
        "extraction_status": "raw-candidate",
    }
    second = {
        **first,
        "record_type": "item",
        "display_name": "New Weapon",
        "subcategory": "new-subcategory",
        "item_type": "new-type",
        "equipment_slot": "new-slot",
        "image_path": "new.png",
        "raw_identifiers": ["new_weapon"],
        "modifier_data": {"new": True},
        "source_metadata": {"source": "second"},
        "extraction_status": "extracted",
    }

    upsert_catalogue_item(connection, first)
    upsert_catalogue_item(connection, second)

    row = connection.execute("select * from catalogue_items where catalogue_id = ?", ("local:weapon",)).fetchone()
    assert row["record_type"] == "item"
    assert row["display_name"] == "New Weapon"
    assert row["subcategory"] == "new-subcategory"
    assert row["item_type"] == "new-type"
    assert row["equipment_slot"] == "new-slot"
    assert row["image_path"] == "new.png"
    assert json.loads(row["raw_identifiers"]) == ["new_weapon"]
    assert json.loads(row["modifier_data"]) == {"new": True}
    assert json.loads(row["source_metadata"]) == {"source": "second"}
    assert row["extraction_status"] == "extracted"


def test_search_owned_items_finds_a_name_and_tells_the_source(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    for catalogue_id, name, category in (
        ("local:item:helm", "Abyss Helm", "armor"),
        ("local:item:ring", "Abyss Ring", "rings"),
    ):
        upsert_catalogue_item(
            connection,
            {
                "catalogue_id": catalogue_id,
                "record_type": "item",
                "display_name": name,
                "category_slug": category,
                "image_path": f"assets/catalogue/{catalogue_id.split(':')[-1]}.png",
                "raw_identifiers": [catalogue_id],
                "extraction_status": "unity-qdb",
            },
        )
    for owned_id, catalogue_id, source, state in (
        ("owned:helm", "local:item:helm", "Eldrith_Character.cerimal", "unique"),
        ("owned:ring", "local:item:ring", "The_Haven_Realm.cerimal", "normal"),
    ):
        upsert_owned_item(
            connection,
            {
                "owned_id": owned_id,
                "import_run_id": "run",
                "source_file_copy": source,
                "source_location": owned_id,
                "raw_identifiers": [catalogue_id],
                "raw_fields": {"itemState": {"status": "decoded", "value": state}},
                "catalogue_id": catalogue_id,
                "parser_confidence": 0.95,
            },
        )

    rows = search_owned_items(connection, "Abyss Helm")

    assert [row["owned_id"] for row in rows] == ["owned:helm"]
    assert rows[0]["source_kind"] == "character"
    assert rows[0]["trust_status"] == "trusted"


def test_search_owned_items_indexes_modifier_catalogue_lookups(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:helm",
            "record_type": "item",
            "display_name": "Lookup Helm",
            "category_slug": "armor",
            "image_path": "assets/catalogue/lookup-helm.png",
            "raw_identifiers": ["lookup_helm"],
            "extraction_status": "unity-qdb",
        },
    )
    for modifier_ref, display_name in (
        ("criticalChanceIncreased", "Critical Chance Increased"),
        ("focusGain", "Focus Gain"),
    ):
        upsert_catalogue_item(
            connection,
            {
                "catalogue_id": f"local:modifier:{modifier_ref}",
                "record_type": "enhancement",
                "display_name": display_name,
                "category_slug": "enchantments",
                "image_path": f"assets/catalogue/{modifier_ref}.png",
                "raw_identifiers": [modifier_ref],
                "modifier_data": {
                    "template": display_name,
                    "modifierSubtype": "enchantment",
                },
                "extraction_status": "unity-qdb",
            },
        )
        upsert_owned_item(
            connection,
            {
                "owned_id": f"owned:{modifier_ref}",
                "import_run_id": "test",
                "source_file_copy": "copy_character",
                "source_location": modifier_ref,
                "raw_identifiers": ["lookup_helm"],
                "raw_fields": {},
                "catalogue_id": "local:item:helm",
                "modifier_rolls": [
                    {
                        "raw_identifiers": [modifier_ref],
                        "modifierSubtype": "enchantment",
                        "qualityNormalized": 0.5,
                        "value_text": "Good",
                    }
                ],
                "parser_confidence": 1.0,
            },
        )

    traced_sql: list[str] = []
    connection.set_trace_callback(traced_sql.append)
    rows = search_owned_items(connection, "", limit=10)
    connection.set_trace_callback(None)

    assert len(rows) == 2
    modifier_catalogue_scans = [
        sql
        for sql in traced_sql
        if "from catalogue_items" in sql.lower() and "record_type in ('enhancement', 'modifier', 'rune')" in sql.lower()
    ]
    assert len(modifier_catalogue_scans) <= 1


def test_find_catalogue_modifier_for_ref_returns_facet_when_requested(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:agile",
            "record_type": "enhancement",
            "display_name": "Agile",
            "category_slug": "facets",
            "raw_identifiers": ["Agile", "staminaRegenIncreased1ModifierA"],
            "modifier_data": {
                "modifierSubtype": "facet",
                "facetEffects": [
                    {"text": "Stamina Regen increased"},
                    {"text": "Focus Gain reduced"},
                ],
            },
            "extraction_status": "unity-qdb",
        },
    )

    record = find_catalogue_modifier_for_ref(connection, "Agile", modifier_type="facet")

    assert record is not None
    assert record["catalogue_id"] == "local:modifier:agile"
    assert record["modifier_data"]["modifierSubtype"] == "facet"
    assert record["modifier_data"]["facetEffects"] == [
        {"text": "Stamina Regen increased"},
        {"text": "Focus Gain reduced"},
    ]


def test_find_catalogue_modifier_for_ref_uses_linked_refs_and_excludes_facets_for_enchantments(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:agile",
            "record_type": "enhancement",
            "display_name": "Agile",
            "category_slug": "facets",
            "raw_identifiers": ["Agile", "staminaRegenIncreased1ModifierA"],
            "modifier_data": {"modifierSubtype": "facet", "facetEffects": [{"text": "Stamina Regen increased"}]},
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:stamina-regen-increased",
            "record_type": "enhancement",
            "display_name": "Stamina Regen increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["staminaRegenIncreased1ModifierA"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["staminaRegenIncreased1"],
                "template": "Stamina Regen increased by {0}",
            },
            "extraction_status": "unity-qdb",
        },
    )

    record = find_catalogue_modifier_for_ref(
        connection,
        "staminaRegenIncreased1ModifierA",
        modifier_type="enchantment",
    )

    assert record is not None
    assert record["catalogue_id"] == "local:modifier:stamina-regen-increased"
    assert record["modifier_data"]["modifierSubtype"] == "enchantment"


def test_find_catalogue_modifier_for_ref_prefers_enchantment_over_facet_for_untyped_collisions(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:a-agile-facet",
            "record_type": "enhancement",
            "display_name": "Agile",
            "category_slug": "facets",
            "raw_identifiers": ["staminaRegenIncreased1ModifierA"],
            "modifier_data": {"modifierSubtype": "facet"},
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:z-agile-enchantment",
            "record_type": "enhancement",
            "display_name": "Agile",
            "category_slug": "enchantments",
            "raw_identifiers": ["staminaRegenIncreased1ModifierA"],
            "modifier_data": {"modifierSubtype": "enchantment"},
            "extraction_status": "unity-qdb",
        },
    )

    record = find_catalogue_modifier_for_ref(connection, "staminaRegenIncreased1ModifierA")

    assert record is not None
    assert record["catalogue_id"] == "local:modifier:z-agile-enchantment"
    assert record["modifier_data"]["modifierSubtype"] == "enchantment"


def test_find_catalogue_modifier_for_ref_uses_local_fact_tables_before_json_scan(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:physical-damage",
            "record_type": "enhancement",
            "display_name": "Physical Damage increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["physicalDamageIncreasedModifierA", "assetGuid:111"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["physicalDamageIncreased"],
            },
            "extraction_status": "unity-qdb",
        },
    )
    connection.execute(
        """
        update catalogue_items
        set raw_identifiers = ?, modifier_data = ?
        where catalogue_id = ?
        """,
        ("[]", '{"modifierSubtype":"enchantment"}', "local:modifier:physical-damage"),
    )
    connection.commit()

    by_linked_ref = find_catalogue_modifier_for_ref(connection, "physicalDamageIncreased", modifier_type="enchantment")
    by_raw_identifier = find_catalogue_modifier_for_ref(
        connection,
        "physicalDamageIncreasedModifierA",
        modifier_type="enchantment",
    )

    assert by_linked_ref is not None
    assert by_linked_ref["catalogue_id"] == "local:modifier:physical-damage"
    assert by_raw_identifier is not None
    assert by_raw_identifier["catalogue_id"] == "local:modifier:physical-damage"


def test_find_catalogue_modifier_for_ref_normalizes_local_fact_identifier_values(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:focus-cost-major",
            "record_type": "enhancement",
            "display_name": "Focus Cost reduced by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["focusCostDecreased.major", "assetGuid:222"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "template": "Focus Cost reduced by {0}",
                "range": {"min": 5, "max": 10},
            },
            "extraction_status": "unity-qdb",
        },
    )
    connection.execute(
        """
        update catalogue_items
        set raw_identifiers = ?, modifier_data = ?
        where catalogue_id = ?
        """,
        ("[]", '{"modifierSubtype":"enchantment","template":"Focus Cost reduced by {0}"}', "local:modifier:focus-cost-major"),
    )
    connection.commit()

    record = find_catalogue_modifier_for_ref(connection, "focusCostDecreasedMajor", modifier_type="enchantment")

    assert record is not None
    assert record["catalogue_id"] == "local:modifier:focus-cost-major"


def test_find_catalogue_modifier_for_ref_prefers_local_rows_over_steam_duplicates(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "steam:rune:advancing-flurry",
            "record_type": "rune",
            "display_name": "Advancing Flurry",
            "category_slug": "runes",
            "raw_identifiers": ["advancingFlurry"],
            "modifier_data": {"modifierSubtype": "equipment-rune"},
            "source_metadata": {"source": "steam-guide"},
            "extraction_status": "steam-guide",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:rune:advancing-flurry",
            "record_type": "rune",
            "display_name": "Advancing Flurry",
            "category_slug": "runes",
            "raw_identifiers": ["advancingFlurry"],
            "modifier_data": {
                "modifierSubtype": "equipment-rune",
                "template": "Advancing Flurry",
            },
            "extraction_status": "unity-qdb",
        },
    )

    record = find_catalogue_modifier_for_ref(connection, "advancingFlurry", modifier_type="equipment-rune")

    assert record is not None
    assert record["catalogue_id"] == "local:rune:advancing-flurry"


def test_enrich_owned_modifier_caches_missing_linked_modifier_refs(tmp_path, monkeypatch):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    lookup_calls: list[tuple[str, str | None]] = []

    def fake_find_catalogue_modifier_for_ref(_connection, modifier_ref, modifier_type=None, **_kwargs):
        lookup_calls.append((str(modifier_ref), modifier_type))
        return None

    monkeypatch.setattr(database_module, "_find_catalogue_modifier_by_catalogue_id", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(database_module, "find_catalogue_modifier_for_ref", fake_find_catalogue_modifier_for_ref)

    modifier = {
        "catalogue_id": "local:enchantment:regular",
        "display_name": "Regular",
        "enhancement_id": "regular",
        "modifierSubtype": "facet",
        "raw_identifiers": ["assetGuid:310966324305448012"],
    }
    lookup_cache: dict[tuple[str, str | None], object] = {}

    database_module._enrich_owned_modifier(connection, modifier, lookup_cache=lookup_cache)
    database_module._enrich_owned_modifier(connection, modifier, lookup_cache=lookup_cache)

    assert Counter(lookup_calls) == Counter(
        {
            ("assetGuid:310966324305448012", "facet"): 1,
            ("regular", "facet"): 1,
            ("local:enchantment:regular", "facet"): 1,
        }
    )


def test_enrich_owned_modifier_uses_lookup_cache_for_hidden_enchantment_ref_asset_guid(tmp_path, monkeypatch):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:enchantment:regular",
            "record_type": "enchantment-ref",
            "display_name": "Regular",
            "category_slug": "enchantments",
            "raw_identifiers": ["regular", "assetGuid:310966324305448012"],
            "modifier_data": {
                "enchantmentId": "regular",
                "unityClass": "EnchantmentDataAsset",
            },
            "extraction_status": "unity-qdb",
        },
    )
    lookup_cache = database_module._catalogue_modifier_lookup_cache(connection, include_enchantment_refs=True)
    lookup_calls: list[tuple[str, str | None]] = []

    def fake_find_catalogue_modifier_for_ref(_connection, modifier_ref, modifier_type=None, **_kwargs):
        lookup_calls.append((str(modifier_ref), modifier_type))
        return None

    monkeypatch.setattr(database_module, "_find_catalogue_modifier_by_catalogue_id", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(database_module, "find_catalogue_modifier_for_ref", fake_find_catalogue_modifier_for_ref)

    enriched, catalogue = database_module._enrich_owned_modifier(
        connection,
        {
            "catalogue_id": "local:enchantment:regular",
            "display_name": "Regular",
            "enhancement_id": "regular",
            "modifierSubtype": "facet",
            "raw_identifiers": ["assetGuid:310966324305448012"],
        },
        lookup_cache=lookup_cache,
    )

    assert lookup_calls == []
    assert catalogue is not None
    assert catalogue["catalogue_id"] == "local:enchantment:regular"
    assert enriched["catalogue_id"] == "local:enchantment:regular"


def test_find_catalogue_id_for_identifier_resolves_asset_guid_and_numeric_identifier_forms(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)

    asset_guid = 3309518401243604794
    catalogue_id = "local:item:chipped-amethyst"
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": catalogue_id,
            "record_type": "item",
            "display_name": "Chipped Amethyst",
            "category_slug": "quick-items",
            "image_path": "assets/catalogue/chipped-amethyst.png",
            "raw_identifiers": [f"assetGuid:{asset_guid}"],
            "extraction_status": "unity-qdb",
        },
    )

    assert find_catalogue_id_for_identifier(connection, f"assetGuid:{asset_guid}") == catalogue_id
    assert find_catalogue_id_for_identifier(connection, str(asset_guid)) == catalogue_id


def test_find_catalogue_id_for_identifier_resolves_related_weapon_family_guid_tokens(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)

    catalogue_id = "local:item:boarskin-tusk"
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": catalogue_id,
            "record_type": "item",
            "display_name": "Boarskin Tusk",
            "category_slug": "weapons",
            "image_path": "assets/catalogue/boarskin-tusk.png",
            "raw_identifiers": ["assetGuid:101"],
            "source_metadata": {
                "identifiers": [
                    "armamentAssetGuid:202",
                    "actionSelectionAssetGuid:303",
                    "colliderAssetGuid:404",
                ]
            },
            "extraction_status": "unity-qdb",
        },
    )

    assert find_catalogue_id_for_identifier(connection, "armamentAssetGuid:202") == catalogue_id
    assert find_catalogue_id_for_identifier(connection, "actionSelectionAssetGuid:303") == catalogue_id
    assert find_catalogue_id_for_identifier(connection, "colliderAssetGuid:404") == catalogue_id

    rows = connection.execute(
        """
        select identifier_type, identifier_value
        from catalogue_local_fact
        where catalogue_id = ?
        order by identifier_type, identifier_value
        """,
        (catalogue_id,),
    ).fetchall()

    assert ("armamentAssetGuid", "202") in {(row["identifier_type"], row["identifier_value"]) for row in rows}
    assert ("actionSelectionAssetGuid", "303") in {(row["identifier_type"], row["identifier_value"]) for row in rows}
    assert ("colliderAssetGuid", "404") in {(row["identifier_type"], row["identifier_value"]) for row in rows}
    assert {(row["identifier_type"], row["identifier_value"]) for row in rows if row["identifier_type"] == "assetGuid"} == {
        ("assetGuid", "101")
    }


def test_search_owned_items_includes_display_for_pending_rolls_and_missing_item_metadata(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:pantlers-trousers",
            "record_type": "item",
            "display_name": "Pantler's Trousers",
            "category_slug": "armor",
            "image_path": "assets/catalogue/pantlers-trousers.png",
            "raw_identifiers": ["pantlersTrousers"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:stamina-regen-increased",
            "record_type": "enhancement",
            "display_name": "Stamina Regen increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["staminaRegenIncreased1ModifierA"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["staminaRegenIncreased1"],
                "template": "Stamina Regen increased by {0}",
                "range": {"min": 3.0, "max": 10.0},
                "valueKind": "percent",
            },
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:pants",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "slot:8",
            "raw_identifiers": ["pantlersTrousers"],
            "raw_fields": {},
            "catalogue_id": "local:item:pantlers-trousers",
            "modifier_rolls": [
                {
                    "enhancement_id": "staminaRegenIncreased1ModifierA",
                    "display_name": "Stamina Regen increased by",
                    "raw_identifiers": ["staminaRegenIncreased1ModifierA"],
                }
            ],
            "parser_confidence": 0.8,
        },
    )

    rows = search_owned_items(connection, "Pantler", limit=10)

    assert [row["owned_id"] for row in rows] == ["owned:pants"]
    display = rows[0]["display"]
    assert display["itemLevel"]["status"] == "item_level_not_decoded"
    assert display["itemLevel"]["displayText"] == "Item level not decoded yet"
    assert display["itemState"]["status"] == "item_state_not_decoded"
    assert display["itemState"]["displayText"] == "Item state not decoded yet"
    assert display["stats"]["status"] == "stats_not_decoded"
    assert display["stats"]["displayText"] == "Stats not decoded yet"
    modifier = display["modifiers"][0]
    assert modifier["status"] == "owned_roll_not_decoded"
    assert modifier["currentValue"] is None
    assert modifier["range"]["displayText"] == "3%-10%"
    assert modifier["displayText"] == "Owned roll not decoded yet; catalogue range 3%-10%"


def test_search_owned_items_includes_decoded_legendary_item_state_in_display(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:reapers-grimace",
            "record_type": "item",
            "display_name": "Reaper's Grimace",
            "category_slug": "armor",
            "image_path": "assets/catalogue/reapers-grimace.png",
            "raw_identifiers": ["reapersGrimace"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:grimace",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "slot:1",
            "raw_identifiers": ["reapersGrimace"],
            "raw_fields": {"itemState": "unique"},
            "catalogue_id": "local:item:reapers-grimace",
            "parser_confidence": 0.9,
        },
    )

    rows = search_owned_items(connection, "Reaper", limit=10)

    assert [row["owned_id"] for row in rows] == ["owned:grimace"]
    assert rows[0]["display"]["itemState"]["status"] == "decoded"
    assert rows[0]["display"]["itemState"]["kind"] == "legendary"
    assert rows[0]["display"]["itemState"]["displayText"] == "Legendary"


def test_search_owned_items_displays_explicitly_decoded_level_state_and_stats(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:reapers-grimace",
            "record_type": "item",
            "display_name": "Reaper's Grimace",
            "category_slug": "armor",
            "image_path": "assets/catalogue/reapers-grimace.png",
            "raw_identifiers": ["reapersGrimace"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:grimace",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "slot:1",
            "raw_identifiers": ["reapersGrimace"],
            "raw_fields": {
                "itemLevel": {"status": "decoded", "value": 17},
                "itemState": {"status": "decoded", "value": "unique"},
                "stats": {"status": "decoded", "values": {"armor": 42, "poise": 7}},
            },
            "catalogue_id": "local:item:reapers-grimace",
            "parser_confidence": 0.9,
        },
    )

    rows = search_owned_items(connection, "Reaper", limit=10)

    display = rows[0]["display"]
    assert display["itemLevel"] == {"status": "decoded", "value": 17, "displayText": "Item Level 17"}
    assert display["itemState"]["kind"] == "legendary"
    assert display["stats"] == {"status": "decoded", "values": {"armor": 42, "poise": 7}, "displayText": None}


def test_search_owned_items_hides_unmatched_diagnostics_by_default(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:boarskin-tusk",
            "record_type": "item",
            "display_name": "Boarskin Tusk",
            "category_slug": "weapons",
            "image_path": "assets/catalogue/boarskin-tusk.png",
            "raw_identifiers": ["boarskinTusk", "assetGuid:982731936155127218"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:trusted",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "assetGuid@byte:42",
            "raw_identifiers": ["assetGuid:982731936155127218"],
            "catalogue_id": "local:item:boarskin-tusk",
            "parser_confidence": 0.65,
            "notes": "Catalogue asset reference probe from copied save bytes; item identity matched by local Unity asset GUID.",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:diagnostic",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "byte:1",
            "raw_identifiers": ["Quantum.AssetRefHeroItemData"],
            "catalogue_id": None,
            "parser_confidence": 0.1,
            "notes": "Low-confidence raw token probe from copied save bytes; not a full .cerimal decode.",
        },
    )

    default_rows = search_owned_items(connection, "", limit=10)
    diagnostic_rows = search_owned_items(connection, "", limit=10, include_diagnostics=True)

    assert default_rows == []
    assert {row["owned_id"] for row in diagnostic_rows} == {"owned:trusted", "owned:diagnostic"}


def test_search_owned_items_hides_low_confidence_catalogue_matches_by_default(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:boarskin-tusk",
            "record_type": "item",
            "display_name": "Boarskin Tusk",
            "category_slug": "weapons",
            "image_path": "assets/catalogue/boarskin-tusk.png",
            "raw_identifiers": ["boarskinTusk"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:matched-raw-token",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "byte:1",
            "raw_identifiers": ["boarskinTusk"],
            "catalogue_id": "local:item:boarskin-tusk",
            "parser_confidence": 0.1,
            "notes": "Low-confidence raw token probe from copied save bytes; identifier happened to match catalogue data.",
        },
    )

    assert search_owned_items(connection, "Boarskin", limit=10) == []
    diagnostic_rows = search_owned_items(connection, "Boarskin", limit=10, include_diagnostics=True)
    assert [row["owned_id"] for row in diagnostic_rows] == ["owned:matched-raw-token"]


def test_search_owned_items_matches_trusted_rows_by_catalogue_category_text(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:boarskin-tusk",
            "record_type": "item",
            "display_name": "Boarskin Tusk",
            "category_slug": "weapons",
            "subcategory": "1Handed / axes",
            "image_path": "assets/catalogue/boarskin-tusk.png",
            "raw_identifiers": ["boarskinTusk"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:trusted",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "Inventory[0]",
            "raw_identifiers": ["assetGuid:982731936155127218"],
            "catalogue_id": "local:item:boarskin-tusk",
            "raw_fields": {"itemPath": "Inventory[0]", "storageKind": "character"},
            "parser_confidence": 0.95,
            "notes": "Decoded CERIMAL item instance.",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:diagnostic",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "byte:1",
            "raw_identifiers": ["weapons"],
            "catalogue_id": None,
            "parser_confidence": 0.1,
            "notes": "Low-confidence diagnostic probe.",
        },
    )

    rows = search_owned_items(connection, "weapons", limit=10)

    assert [row["owned_id"] for row in rows] == ["owned:trusted"]
    assert rows[0]["catalogue_category_slug"] == "weapons"
    assert rows[0]["catalogue_subcategory"] == "1Handed / axes"


def test_search_owned_items_hides_catalogue_backed_probe_matches_by_default(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:boarskin-tusk",
            "record_type": "item",
            "display_name": "Boarskin Tusk",
            "category_slug": "weapons",
            "image_path": "assets/catalogue/boarskin-tusk.png",
            "raw_identifiers": ["boarskinTusk"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:probe",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "assetGuid@byte:42",
            "raw_identifiers": ["assetGuid:982731936155127218"],
            "catalogue_id": "local:item:boarskin-tusk",
            "parser_confidence": 0.65,
            "notes": "Trusted catalogue match from copied save bytes.",
        },
    )

    assert search_owned_items(connection, "Boarskin", limit=10) == []
    diagnostic_rows = search_owned_items(connection, "Boarskin", limit=10, include_diagnostics=True)
    assert [row["owned_id"] for row in diagnostic_rows] == ["owned:probe"]
    assert diagnostic_rows[0]["trust_status"] == "diagnostic"


def test_upsert_owned_item_self_heals_modifier_rolls_to_catalogue_metadata(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:critical-chance-increased-modifier-a",
            "record_type": "enhancement",
            "display_name": "Critical Hit Chance increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["criticalChanceIncreasedModifierA", "criticalChanceIncreased"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["criticalChanceIncreased"],
                "template": "Critical Hit Chance increased by {0}",
                "range": {"min": 2.0, "max": 5.0},
                "valueKind": "percent",
            },
            "extraction_status": "unity-qdb",
        },
    )

    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:helm",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "Inventory.Items[0]",
            "raw_identifiers": ["helm"],
            "raw_fields": {},
            "catalogue_id": None,
            "modifier_rolls": [
                {
                    "enhancement_id": "criticalChanceIncreased",
                    "display_name": "Stale Critical",
                    "range": {"min": 90.0, "max": 99.0},
                    "power": 11,
                }
            ],
            "parser_confidence": 0.95,
        },
    )

    row = connection.execute(
        "select modifier_rolls from owned_items where owned_id = ?",
        ("owned:helm",),
    ).fetchone()
    [stored_roll] = json.loads(row["modifier_rolls"])

    assert stored_roll["catalogue_id"] == "local:modifier:critical-chance-increased-modifier-a"
    assert stored_roll["display_name"] == "Critical Hit Chance increased by {0}"
    assert stored_roll["range"] == {"min": 2.0, "max": 5.0}
    assert stored_roll["valueKind"] == "percent"
    assert stored_roll["modifierSubtype"] == "enchantment"
    assert stored_roll["power"] == 11


def test_initialize_database_backfills_stale_owned_modifier_rolls(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    modifier_catalogue_id = "local:modifier:critical-chance-increased-modifier-a"
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": modifier_catalogue_id,
            "record_type": "enhancement",
            "display_name": "Critical Hit Chance increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["criticalChanceIncreasedModifierA", "criticalChanceIncreased"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["criticalChanceIncreased"],
                "template": "Critical Hit Chance increased by {0}",
                "range": {"min": 12.0, "max": 30.0},
                "valueKind": "percent",
            },
            "extraction_status": "unity-qdb",
        },
    )
    connection.execute(
        """
        insert into owned_items (
            owned_id, import_run_id, source_file_copy, source_location,
            raw_identifiers, raw_fields, catalogue_id, quantity, modifier_rolls,
            parser_confidence, notes, search_text
        )
        values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "owned:stale",
            "run",
            "character.cerimal",
            "Inventory.Items[1]",
            json.dumps(["helm"]),
            json.dumps({}),
            None,
            None,
            json.dumps(
                [
                    {
                        "enhancement_id": "criticalChanceIncreased",
                        "display_name": "Old Critical",
                        "range": {"min": 1.0, "max": 2.0},
                    }
                ]
            ),
            0.95,
            "",
            "",
        ),
    )
    connection.commit()

    initialize_database(connection)

    row = connection.execute(
        "select modifier_rolls from owned_items where owned_id = ?",
        ("owned:stale",),
    ).fetchone()
    [stored_roll] = json.loads(row["modifier_rolls"])

    assert stored_roll["catalogue_id"] == modifier_catalogue_id
    assert stored_roll["display_name"] == "Critical Hit Chance increased by {0}"
    assert stored_roll["range"] == {"min": 12.0, "max": 30.0}
    assert stored_roll["valueKind"] == "percent"


def test_owned_display_uses_catalogue_range_when_modifier_has_catalogue_id(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:criticalChanceIncreased",
            "record_type": "enhancement",
            "display_name": "Critical Hit Chance increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["criticalChanceIncreased"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["criticalChanceIncreased"],
                "template": "Critical Hit Chance increased by {0}",
                "range": {"min": 3.0, "max": 10.0},
                "valueKind": "percent",
            },
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:reapersGrimace",
            "record_type": "item",
            "display_name": "Reaper's Grimace",
            "category_slug": "armor",
            "image_path": "assets/catalogue/reapers-grimace.png",
            "raw_identifiers": ["reapersGrimace"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:helm",
            "import_run_id": "run",
            "source_file_copy": "realm.cerimal",
            "source_location": "slot:4",
            "raw_identifiers": ["reapersGrimace"],
            "catalogue_id": "local:item:reapersGrimace",
            "modifier_rolls": [
                {
                    "catalogue_id": "local:modifier:criticalChanceIncreased",
                    "enhancement_id": "criticalChanceIncreased",
                    "display_name": "Critical Hit Chance increased by",
                    "power": 7,
                }
            ],
            "parser_confidence": 0.9,
        },
    )

    rows = search_owned_items(connection, "")

    assert [row["owned_id"] for row in rows] == ["owned:helm"]
    assert rows[0]["display"]["modifiers"][0]["currentValue"] == 7
    assert rows[0]["display"]["modifiers"][0]["range"]["displayText"] == "3%-10%"
    assert rows[0]["display"]["modifiers"][0]["displayText"] == "7% (range 3%-10%)"


def test_owned_display_ignores_stale_cached_range_when_catalogue_row_has_current_range(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:critical-chance-increased-modifier-a",
            "record_type": "enhancement",
            "display_name": "Critical Hit Chance increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["criticalChanceIncreasedModifierA", "criticalChanceIncreased"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["criticalChanceIncreased"],
                "template": "Critical Hit Chance increased by {0}",
                "range": {"min": 2.0, "max": 5.0},
                "valueKind": "percent",
            },
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:razor-cap",
            "record_type": "item",
            "display_name": "Razor Cap",
            "category_slug": "armor",
            "image_path": "assets/catalogue/razor-cap.png",
            "raw_identifiers": ["razorCap"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:cap",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "slot:3",
            "raw_identifiers": ["razorCap"],
            "catalogue_id": "local:item:razor-cap",
            "modifier_rolls": [
                {
                    "catalogue_id": "local:modifier:critical-chance-increased-modifier-a",
                    "enhancement_id": "criticalChanceIncreased",
                    "range": {"min": 90.0, "max": 99.0},
                    "valueKind": "percent",
                    "qualityNormalized": 0.5,
                }
            ],
            "parser_confidence": 0.95,
        },
    )

    [row] = search_owned_items(connection, "Razor", limit=10)
    modifier = row["display"]["modifiers"][0]

    assert modifier["displayText"] == "4% (range 2%-5%)"
    assert modifier["range"]["displayText"] == "2%-5%"


def test_owned_display_promotes_bare_enchantment_row_to_linked_modifier_family(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:enchantment:critical-chance-increased",
            "record_type": "enchantment-ref",
            "display_name": "Critical Chance Increased",
            "category_slug": "enchantments",
            "raw_identifiers": ["criticalChanceIncreased", "assetGuid:111"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "enchantmentId": "criticalChanceIncreased",
            },
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:critical-chance-increased-modifier-a",
            "record_type": "enhancement",
            "display_name": "Critical Hit Chance increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["criticalChanceIncreasedModifierA", "assetGuid:222"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["criticalChanceIncreased"],
                "template": "Critical Hit Chance increased by {0}",
                "range": {"min": 2.0, "max": 5.0},
                "valueKind": "percent",
            },
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:barbed-cap",
            "record_type": "item",
            "display_name": "Barbed Cap",
            "category_slug": "armor",
            "image_path": "assets/catalogue/barbed-cap.png",
            "raw_identifiers": ["barbedCap"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:barbed-cap",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "slot:4",
            "raw_identifiers": ["barbedCap"],
            "catalogue_id": "local:item:barbed-cap",
            "modifier_rolls": [
                {
                    "catalogue_id": "local:enchantment:critical-chance-increased",
                    "enhancement_id": "criticalChanceIncreased",
                    "display_name": "Critical Chance Increased",
                    "qualityNormalized": 0.8,
                }
            ],
            "parser_confidence": 0.95,
        },
    )

    [row] = search_owned_items(connection, "Barbed", limit=10)
    modifier = row["display"]["modifiers"][0]

    assert modifier["displayText"] == "4% (range 2%-5%)"
    assert modifier["modifierSubtype"] == "enchantment"


def test_owned_display_keeps_quality_when_no_range_exists(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:oddly-weird-modifier",
            "record_type": "enhancement",
            "display_name": "Oddly Weird by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["oddlyWeirdModifierA", "oddlyWeird"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "template": "Oddly Weird by {0}",
            },
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:scraps-of-reality",
            "record_type": "item",
            "display_name": "Scraps of Reality",
            "category_slug": "rings",
            "image_path": "assets/catalogue/scraps-of-reality.png",
            "raw_identifiers": ["scrapsOfReality"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:trinket",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "slot:6",
            "raw_identifiers": ["scrapsOfReality"],
            "catalogue_id": "local:item:scraps-of-reality",
            "modifier_rolls": [
                {
                    "enhancement_id": "oddlyWeird",
                    "catalogue_id": "local:modifier:oddly-weird-modifier",
                    "qualityNormalized": 0.9,
                }
            ],
            "parser_confidence": 0.95,
        },
    )

    rows = search_owned_items(connection, "")
    matched = rows[0]["display"]["modifiers"][0]
    assert matched["status"] == "decoded_quality"
    assert matched["displayText"] == "Quality 90%"


def test_owned_display_uses_catalogue_facet_effects_when_modifier_has_catalogue_id(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:agile",
            "record_type": "enhancement",
            "display_name": "Agile",
            "category_slug": "facets",
            "raw_identifiers": ["Agile"],
            "modifier_data": {
                "modifierSubtype": "facet",
                "facetEffects": [
                    {"text": "Stamina Regen increased"},
                    {"text": "Focus Gain reduced"},
                ],
            },
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:a-shoes",
            "record_type": "item",
            "display_name": "A Shoes",
            "category_slug": "armor",
            "image_path": "assets/catalogue/a-shoes.png",
            "raw_identifiers": ["a-shoes"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:a-shoes",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "slot:1",
            "raw_identifiers": ["a-shoes"],
            "catalogue_id": "local:item:a-shoes",
            "modifier_rolls": [
                {
                    "catalogue_id": "local:modifier:agile",
                    "enhancement_id": "Agile",
                    "display_name": "Agile",
                    "modifierSubtype": "facet",
                    "value_text": "Tier 1",
                }
            ],
            "parser_confidence": 0.8,
        },
    )

    rows = search_owned_items(connection, "")

    assert [row["owned_id"] for row in rows] == ["owned:a-shoes"]
    assert rows[0]["display"]["modifiers"][0]["facetEffects"] == [
        {"text": "Stamina Regen increased"},
        {"text": "Focus Gain reduced"},
    ]


def test_owned_display_infers_keyword_facet_catalogue_metadata(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:stamina-regen-increased1-modifier-a",
            "record_type": "enhancement",
            "display_name": "Agile",
            "category_slug": "enchantments",
            "raw_identifiers": [
                "staminaRegenIncreased1ModifierA",
                "keywords.facets.staminaRegenIncreased1.Name",
            ],
            "modifier_data": {
                "template": "Agile",
                "descriptionId": "keywords.facets.staminaRegenIncreased1.Name",
                "unityClass": "ModifierDataAsset",
            },
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:a-shoes",
            "record_type": "item",
            "display_name": "A Shoes",
            "category_slug": "armor",
            "image_path": "assets/catalogue/a-shoes.png",
            "raw_identifiers": ["a-shoes"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": "owned:a-shoes",
            "import_run_id": "run",
            "source_file_copy": "character.cerimal",
            "source_location": "slot:1",
            "raw_identifiers": ["a-shoes"],
            "catalogue_id": "local:item:a-shoes",
            "modifier_rolls": [
                {
                    "catalogue_id": "local:modifier:stamina-regen-increased1-modifier-a",
                    "enhancement_id": "staminaRegenIncreased1",
                    "display_name": "Agile",
                }
            ],
            "parser_confidence": 0.8,
        },
    )

    from app.wicked_app.database import search_owned_items

    rows = search_owned_items(connection, "A Shoes", limit=10)

    assert rows[0]["display"]["modifiers"][0]["modifierSubtype"] == "facet"
    assert rows[0]["display"]["modifiers"][0]["fixed"] is True


def test_app_exposes_database_lock_and_closes_connection(tmp_path):
    settings = AppSettings(data_root=tmp_path / "data")
    app = create_app(settings)

    assert hasattr(app.state, "database_lock")
    app.state.database.execute("select 1").fetchone()

    for handler in app.router.on_shutdown:
        handler()

    with pytest.raises(sqlite3.ProgrammingError):
        app.state.database.execute("select 1").fetchone()


def test_owned_source_kind_preserves_vendor_and_rewards(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    from app.wicked_app.database import owned_source_kind

    assert owned_source_kind("The_Haven_Realm.cerimal", {"storageKind": "vendor_stock"}) == "vendor_stock"
    assert owned_source_kind("The_Haven_Realm.cerimal", {"storageKind": "VENDOR_STOCK"}) == "vendor_stock"
    assert (
        owned_source_kind("The_Haven_Realm.cerimal", {"storageKind": "generated_activity_reward"})
        == "generated_activity_reward"
    )
    assert (
        owned_source_kind("The_Haven_Realm.cerimal", {"storageKind": "generated-activity-reward"})
        == "generated_activity_reward"
    )
    assert owned_source_kind("Eldrith_Character.cerimal", {}) == "character"
    assert owned_source_kind("The_Haven_Realm.cerimal", {}) == "realm"


def test_a_saved_enchantment_finds_its_text_and_values(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    for item in (
        {
            "catalogue_id": "local:enchantment:durability",
            "record_type": "enchantment-ref",
            "display_name": "Durability",
            "category_slug": "enchantments",
            "raw_identifiers": ["durabilityIncreased", "assetGuid:11"],
            "modifier_data": {"enchantmentId": "durabilityIncreased", "unityClass": "EnchantmentDataAsset"},
            "extraction_status": "unity-qdb",
        },
        {
            "catalogue_id": "local:modifier:durability",
            "record_type": "enhancement",
            "display_name": "Durability increased by {0}",
            "category_slug": "enchantments",
            "raw_identifiers": ["durabilityIncreasedModifierA", "assetGuid:22"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["durabilityIncreased"],
                "template": "Durability increased by {0}",
            },
            "extraction_status": "unity-qdb",
        },
    ):
        upsert_catalogue_item(connection, item)

    rebuild_catalogue_enchantment_modifier_bridge(connection)

    link = catalogue_enchantment_modifier_bridge_index(connection)[11]
    assert link["catalogue_id"] == "local:modifier:durability"
    assert link["template"] == "Durability increased by {0}"
