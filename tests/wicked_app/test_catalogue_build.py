from __future__ import annotations


from app.wicked_app.database import (
    clear_game_catalogue_snapshot,
    connect_database,
    initialize_database,
    upsert_catalogue_item,
    upsert_owned_item,
)


def test_clear_game_catalogue_snapshot_nulls_owned_references_before_delete(tmp_path):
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
            "owned_id": "owned:1",
            "import_run_id": "import:1",
            "source_file_copy": tmp_path / "imports" / "stash.cerimal",
            "source_location": "stash/0",
            "raw_identifiers": ["reapersGrimace"],
            "catalogue_id": "local:item:reapers-grimace",
            "quantity": 1,
            "modifier_rolls": [],
            "parser_confidence": 0.9,
        },
    )

    clear_game_catalogue_snapshot(connection)

    owned_row = connection.execute(
        "select catalogue_id from owned_items where owned_id = ?",
        ("owned:1",),
    ).fetchone()
    catalogue_rows = connection.execute(
        "select count(*) from catalogue_items where catalogue_id = ?",
        ("local:item:reapers-grimace",),
    ).fetchone()[0]

    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:reapers-grimace",
            "record_type": "item",
            "display_name": "Reaper's Grimace",
            "category_slug": "armor",
            "raw_identifiers": ["reapersGrimace"],
            "extraction_status": "unity-qdb",
        },
    )
    rebuilt_row = connection.execute(
        "select display_name from catalogue_items where catalogue_id = ?",
        ("local:item:reapers-grimace",),
    ).fetchone()

    assert owned_row["catalogue_id"] is None
    assert catalogue_rows == 0
    assert rebuilt_row["display_name"] == "Reaper's Grimace"
