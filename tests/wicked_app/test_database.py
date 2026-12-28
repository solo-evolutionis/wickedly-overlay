from __future__ import annotations

import json
import sqlite3

import pytest

from app.wicked_app.api import create_app
from app.wicked_app.database import (
    connect_database,
    initialize_database,
    list_owned_items,
    upsert_catalogue_item,
    upsert_owned_item,
)
from app.wicked_app.owned_display import _build_modifier_display
from app.wicked_app.settings import AppSettings


def _add_item(connection, slug: str, name: str, category: str, **owned) -> None:
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": f"local:item:{slug}",
            "record_type": "item",
            "display_name": name,
            "category_slug": category,
            "image_path": f"assets/catalogue/{slug}.png",
            "raw_identifiers": [slug],
        },
    )
    upsert_owned_item(
        connection,
        {
            "owned_id": f"owned:{slug}",
            "source_file_copy": "Eldrith_Character.cerimal",
            "source_location": f"Inventory[{slug}]",
            "catalogue_id": f"local:item:{slug}",
            **owned,
        },
    )


def test_initialize_database_accepts_plain_sqlite_connection(tmp_path):
    connection = sqlite3.connect(tmp_path / "wicked.sqlite3")

    initialize_database(connection)

    assert list_owned_items(connection) == []


def test_foreign_keys_are_enforced(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)

    with pytest.raises(sqlite3.IntegrityError):
        _add_item(connection, "helm", "Abyss Helm", "armor", catalogue_id="local:item:not-in-the-catalogue")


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
        "image_path": "old.png",
        "raw_identifiers": ["old_weapon"],
        "modifier_data": {"old": True},
    }
    second = {
        **first,
        "record_type": "item",
        "display_name": "New Weapon",
        "subcategory": "new-subcategory",
        "item_type": "new-type",
        "image_path": "new.png",
        "raw_identifiers": ["new_weapon"],
        "modifier_data": {"new": True},
    }

    upsert_catalogue_item(connection, first)
    upsert_catalogue_item(connection, second)

    row = connection.execute("select * from catalogue_items where catalogue_id = ?", ("local:weapon",)).fetchone()
    assert row["record_type"] == "item"
    assert row["display_name"] == "New Weapon"
    assert row["subcategory"] == "new-subcategory"
    assert row["item_type"] == "new-type"
    assert row["image_path"] == "new.png"
    assert json.loads(row["raw_identifiers"]) == ["new_weapon"]
    assert json.loads(row["modifier_data"]) == {"new": True}


def test_owned_items_are_sorted_by_name_and_know_their_catalogue_row_and_source(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    _add_item(connection, "ring", "Abyss Ring", "rings", source_file_copy="The_Haven_Realm.cerimal")
    _add_item(connection, "helm", "Abyss Helm", "armor")

    fields = ("catalogue_display_name", "catalogue_category_slug", "catalogue_image_path", "source_kind")

    assert [tuple(item[field] for field in fields) for item in list_owned_items(connection)] == [
        ("Abyss Helm", "armor", "assets/catalogue/helm.png", "character"),
        ("Abyss Ring", "rings", "assets/catalogue/ring.png", "realm"),
    ]


@pytest.mark.parametrize(
    ("roll", "status", "text", "limits"),
    [
        ({"range": {"min": 3.0, "max": 10.0}, "valueKind": "percent"}, "owned_roll_not_decoded", "", "3%-10%"),
        ({"qualityNormalized": 0.9}, "decoded_quality", "Quality 90%", None),
    ],
    ids=["a range without a value", "a quality without a range"],
)
def test_a_roll_shows_what_is_known(roll, status, text, limits):
    shown = _build_modifier_display(roll)

    assert (shown["status"], shown["displayText"], shown["currentValue"]) == (status, text, None)
    assert (shown["range"] or {}).get("displayText") == limits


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


TABLES_OF_VERSION_1 = """
    create table item_categories (slug text primary key, display_name text not null, group_name text not null);
    create table catalogue_items (
        catalogue_id text primary key, record_type text not null, display_name text not null, category_slug text,
        subcategory text, item_type text, equipment_slot text, image_path text,
        raw_identifiers text not null default '[]', modifier_data text not null default '{}',
        source_metadata text not null default '{}', extraction_status text not null, search_text text not null,
        foreign key(category_slug) references item_categories(slug)
    );
    create table owned_items (
        owned_id text primary key, import_run_id text not null, source_file_copy text not null,
        source_location text not null, raw_identifiers text not null default '[]',
        raw_fields text not null default '{}', catalogue_id text, quantity integer,
        modifier_rolls text not null default '[]', parser_confidence real not null,
        notes text not null default '', search_text text not null,
        foreign key(catalogue_id) references catalogue_items(catalogue_id)
    );
    create index idx_owned_items_catalogue_id on owned_items(catalogue_id);
    create index idx_catalogue_items_record_category_name on catalogue_items(record_type, category_slug, display_name);
    create table catalogue_local_fact (
        catalogue_id text references catalogue_items(catalogue_id) on delete cascade, metadata text
    );
    create table catalogue_enchantment_modifier_bridge (
        enchantment_catalogue_id text references catalogue_items(catalogue_id) on delete cascade
    );
    create table builds (id integer primary key, name text not null, pieces text not null, active integer not null default 0);

    insert into item_categories values ('armor', 'Armor', 'Equipment');
    insert into catalogue_items (catalogue_id, record_type, display_name, category_slug, extraction_status, search_text)
    values ('category:armor', 'category', 'Armor', 'armor', 'seeded', ''),
           ('local:item:helm', 'item', 'Abyss Helm', 'armor', 'unity-qdb', '');
    insert into owned_items (owned_id, import_run_id, source_file_copy, source_location, raw_fields, catalogue_id, quantity, parser_confidence, search_text)
    values ('owned:helm', 'run', 'Character.cerimal', 'Inventory[0]', '{"seed": 5}', 'local:item:helm', 2, 0.95, ''),
           ('owned:guess', 'run', 'Realm.cerimal', 'PersistentItemInstance@byte:12', '{}', 'local:item:helm', 1, 0.5, ''),
           ('owned:old-guess', 'run', 'Realm.cerimal', 'byte:1', '{}', 'local:item:helm', 1, 0.5, '');
    insert into builds (name, pieces) values ('Bleed', '[]');
"""


def test_a_database_of_version_1_keeps_the_items_and_loses_the_rest(tmp_path):
    path = tmp_path / "wicked.sqlite3"
    connection = connect_database(path)
    connection.executescript(TABLES_OF_VERSION_1)
    connection.executemany("insert into catalogue_local_fact values ('category:armor', ?)", [("x" * 1000,)] * 1000)
    connection.commit()
    connection.close()
    old_size = path.stat().st_size

    connection = connect_database(path)
    initialize_database(connection)

    [item] = list_owned_items(connection)
    assert (item["owned_id"], item["catalogue_display_name"], item["quantity"]) == ("owned:helm", "Abyss Helm", 2)
    assert item["raw_fields"] == {"seed": 5}
    assert connection.execute("select name from builds").fetchone()["name"] == "Bleed"
    assert _schema(connection) == _schema(_new_database(tmp_path / "new.sqlite3"))
    assert connection.execute("pragma foreign_key_check").fetchall() == []
    connection.close()
    assert path.stat().st_size < old_size / 2


def _new_database(path):
    connection = connect_database(path)
    initialize_database(connection)
    return connection


def _schema(connection) -> dict[str, list[str]]:
    names = [row["name"] for row in connection.execute("select name from sqlite_master where name not like 'sqlite_%'")]
    return {name: [column["name"] for column in connection.execute(f"pragma table_info({name})")] for name in names}
