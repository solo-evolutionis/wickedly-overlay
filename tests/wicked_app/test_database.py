from __future__ import annotations

import json
import sqlite3

import pytest

from app.wicked_app.api import create_app
from app.wicked_app.database import (
    DEFAULT_CATEGORIES,
    connect_database,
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
                    "display_name": "Stamina Regen increased by {0}",
                    "range": {"min": 3.0, "max": 10.0},
                    "valueKind": "percent",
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

    rows = search_owned_items(connection, "weapons", limit=10)

    assert [row["owned_id"] for row in rows] == ["owned:trusted"]
    assert rows[0]["catalogue_category_slug"] == "weapons"
    assert rows[0]["catalogue_subcategory"] == "1Handed / axes"


def test_owned_display_keeps_quality_when_no_range_exists(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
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
                    "display_name": "Oddly Weird by {0}",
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


def test_a_database_of_version_1_loses_its_old_tables_and_gives_the_space_back(tmp_path):
    path = tmp_path / "wicked.sqlite3"
    connection = connect_database(path)
    initialize_database(connection)
    connection.executescript(
        """
        create table catalogue_local_fact (
            catalogue_id text references catalogue_items(catalogue_id) on delete cascade, metadata text
        );
        create table catalogue_enchantment_modifier_bridge (
            enchantment_catalogue_id text references catalogue_items(catalogue_id) on delete cascade
        );
        """
    )
    connection.executemany("insert into catalogue_local_fact values ('category:armor', ?)", [("x" * 1000,)] * 1000)
    connection.execute("insert into builds (name, pieces) values ('Bleed', '[]')")
    connection.commit()
    connection.close()
    old_size = path.stat().st_size

    connection = connect_database(path)
    initialize_database(connection)

    tables = {row["name"] for row in connection.execute("select name from sqlite_master where type = 'table'")}
    assert not tables & {"catalogue_local_fact", "catalogue_enchantment_modifier_bridge"}
    assert connection.execute("select name from builds").fetchone()["name"] == "Bleed"
    connection.close()
    assert path.stat().st_size < old_size / 2
