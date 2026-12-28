from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest
import zstandard as zstd
from fastapi.testclient import TestClient

from app.wicked_app import api as api_module
from app.wicked_app import save_import as save_import_module
from app.wicked_app.api import create_app
from app.wicked_app.database import (
    catalogue_enchantment_asset_guid_index,
    catalogue_item_asset_guid_index,
    connect_database,
    initialize_database,
    search_owned_items,
    upsert_catalogue_item,
    upsert_owned_item,
)
from app.wicked_app.merchants import Merchants
from app.wicked_app.player_items import player_items
from app.wicked_app.save_import import (
    UnreadableSave,
    import_save_files,
    inventory_snapshot_owned_candidates,
    parse_decoded_cerimal_inventory_candidates,
)
from app.wicked_app.settings import AppSettings
from app.wicked_app.updates import Updates
from tests.wicked_app.test_cerimal import _doc, _inventory_schema, _realm_inventory_schema

SWORD, CLAY = 1379645004017653480, 145050438693965008


def _save(*guids: int, loose: bytes = b"") -> bytes:
    items = b"".join(_item(guid) for guid in guids)
    return _doc(_realm_inventory_schema(), b"\x00", b"\x02\x02" + bytes([len(guids)]) + items + loose)


def _item(guid: int) -> bytes:
    return struct.pack("<Qiiii", guid, 0, 1, 1, 100)


def _database(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    _add_sword_and_clay(connection)
    return connection


def _add_sword_and_clay(connection) -> None:
    for name, guid in (("Iron Sword", SWORD), ("Clay", CLAY)):
        upsert_catalogue_item(
            connection,
            {
                "catalogue_id": f"local:item:{guid}",
                "record_type": "item",
                "display_name": name,
                "raw_identifiers": [f"assetGuid:{guid}"],
                "extraction_status": "unity-qdb",
            },
        )


def _names(connection) -> list[str]:
    return [row["catalogue_display_name"] for row in search_owned_items(connection, "")]


def _write_save(tmp_path, name: str, content: bytes):
    path = tmp_path / "saves" / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    return path


def test_import_copies_the_saves_and_never_changes_them(tmp_path):
    connection = _database(tmp_path)
    character = _write_save(tmp_path, "LOCAL_Character_A.cerimal", _save(SWORD))
    realm = _write_save(tmp_path, "LOCAL_Realm_A.cerimal", _save(CLAY))

    result = import_save_files(connection, tmp_path / "imports", [character, realm])

    assert result["ownedCandidates"] == 2
    assert (character.read_bytes(), realm.read_bytes()) == (_save(SWORD), _save(CLAY))
    assert all(str(tmp_path / "imports" / "save") in copied["copiedPath"] for copied in result["copied"])
    assert _names(connection) == ["Clay", "Iron Sword"]


def test_only_items_that_the_save_lists_are_yours(tmp_path):
    connection = _database(tmp_path)
    realm = _write_save(tmp_path, "LOCAL_Realm_A.cerimal", _save(SWORD, loose=_item(CLAY) + b"item_resource_clay"))

    import_save_files(connection, tmp_path / "imports", [realm])

    assert _names(connection) == ["Iron Sword"]


@pytest.mark.parametrize(
    "content",
    [b"\0item_resource_clay\0", _save(SWORD)[:-1], _doc(_realm_inventory_schema(), b"", b"packed", compression=1)],
    ids=["another file", "half a save", "no dictionary"],
)
def test_an_unreadable_save_is_refused_and_changes_nothing(tmp_path, content):
    connection = _database(tmp_path)
    import_save_files(connection, tmp_path / "imports", [_write_save(tmp_path, "LOCAL_Realm_A.cerimal", _save(SWORD))])

    with pytest.raises(UnreadableSave, match="LOCAL_Realm_B.cerimal cannot be read"):
        import_save_files(connection, tmp_path / "imports", [_write_save(tmp_path, "LOCAL_Realm_B.cerimal", content)])

    assert _names(connection) == ["Iron Sword"]


def test_reading_the_same_save_again_gives_the_same_items(tmp_path):
    connection = _database(tmp_path)
    character = _write_save(tmp_path, "LOCAL_Character_A.cerimal", _save(SWORD))

    import_save_files(connection, tmp_path / "imports", [character])
    second = import_save_files(connection, tmp_path / "imports", [character])

    [row] = search_owned_items(connection, "")
    assert row["import_run_id"] == second["importRunId"]


def test_another_save_replaces_the_items(tmp_path):
    connection = _database(tmp_path)

    import_save_files(connection, tmp_path / "imports", [_write_save(tmp_path, "LOCAL_Character_A.cerimal", _save(SWORD))])
    import_save_files(connection, tmp_path / "imports", [_write_save(tmp_path, "LOCAL_Character_B.cerimal", _save(CLAY))])

    assert _names(connection) == ["Clay"]


def test_import_save_files_batches_owned_item_commits(tmp_path, monkeypatch):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    character = tmp_path / "saves" / "LOCAL_Character_A.cerimal"
    character.parent.mkdir()
    character.write_bytes(b"CERIMAL-test")

    def fake_decoded_candidates(*args, **kwargs):
        source_copy = args[0]
        import_run_id = kwargs["import_run_id"]
        return [
            {
                "owned_id": "owned:alpha",
                "import_run_id": import_run_id,
                "source_file_copy": str(source_copy),
                "source_location": "Inventory[0]",
                "raw_identifiers": ["item_alpha"],
                "raw_fields": {},
                "catalogue_id": None,
                "quantity": 1,
                "modifier_rolls": [],
                "parser_confidence": 0.9,
                "notes": "decoded",
            },
            {
                "owned_id": "owned:beta",
                "import_run_id": import_run_id,
                "source_file_copy": str(source_copy),
                "source_location": "Inventory[1]",
                "raw_identifiers": ["item_beta"],
                "raw_fields": {},
                "catalogue_id": None,
                "quantity": 1,
                "modifier_rolls": [],
                "parser_confidence": 0.9,
                "notes": "decoded",
            },
        ]

    commit_flags: list[bool] = []

    def recording_upsert(connection, item, *, commit=True):
        commit_flags.append(commit)
        return upsert_owned_item(connection, item, commit=commit)

    monkeypatch.setattr(save_import_module, "parse_decoded_cerimal_inventory_candidates", fake_decoded_candidates)
    monkeypatch.setattr(save_import_module, "upsert_owned_item", recording_upsert)

    result = import_save_files(connection, tmp_path / "imports", [character])

    assert result["ownedCandidates"] == 2
    assert commit_flags == [False, False]
    assert connection.execute("select count(*) from owned_items").fetchone()[0] == 2


def test_inventory_snapshot_candidates_store_decoded_item_fields_and_quality(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    item_guid = 1379645004017653480
    enchantment_guid = 1559287613257208805
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:mad-brambler-drapings",
            "record_type": "item",
            "display_name": "Mad Brambler Drapings",
            "category_slug": "armor",
            "image_path": "assets/catalogue/mad-brambler-drapings.png",
            "raw_identifiers": ["madBramblerDrapings", f"assetGuid:{item_guid}"],
            "extraction_status": "unity-qdb",
        },
    )

    [candidate] = inventory_snapshot_owned_candidates(
        tmp_path / "character.cerimal",
        import_run_id="run",
        inventory_items=[
            {
                "index": 0,
                "itemPath": "Inventory[0]",
                "assetGuid": str(item_guid),
                "level": 12,
                "creationLevel": 10,
                "seed": 123456,
                "rarityNum": 2,
                "durability": 75,
                "stackCount": 1,
                "slotNum": 3,
                "enchantmentGuids": [str(enchantment_guid)],
                "enchantmentQualities": ["9223325240971522048"],
                "enchantmentExaltStacks": [4],
                "traitGuid": "",
            }
        ],
        catalogue_asset_guid_items=[
            {
                "catalogue_id": "local:item:mad-brambler-drapings",
                "display_name": "Mad Brambler Drapings",
                "category_slug": "armor",
                "asset_guid": item_guid,
            }
        ],
        catalogue_asset_guid_enchantments=[
            {
                "display_name": "Physical Damage increased by {0}",
                "template": "Physical Damage increased by {0}",
                "asset_guid": enchantment_guid,
                "raw_identifiers": ["physicalDamageIncreased", "assetGuid:1559287613257208805"],
            }
        ],
    )
    upsert_owned_item(connection, candidate)

    [row] = search_owned_items(connection, "Mad Brambler", limit=10)
    assert row["parser_confidence"] == 0.95
    assert row["quantity"] == 1
    assert row["display"]["itemLevel"]["displayText"] == "Item Level 12"
    assert row["display"]["itemState"]["displayText"] == "Plagued"
    assert row["raw_fields"]["creationLevel"] == 10
    assert row["raw_fields"]["seed"] == 123456
    assert row["display"]["stats"]["values"] == {
        "durability": 75,
        "stackCount": 1,
        "slot": 3,
    }
    assert row["modifier_rolls"][0]["qualityNormalized"] == 0.5
    assert row["modifier_rolls"][0]["exaltStacks"] == 4
    assert row["display"]["modifiers"][0]["displayText"] == "Quality 50%"


def test_an_enchantment_shows_the_text_that_the_game_links_to_its_id(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    for record_type, name, identifiers, modifier_data in (
        ("item", "Ring", ["assetGuid:1"], {}),
        ("enhancement", "Damage Taken increased by {0}", ["damageResistanceReduced"], {"template": "Damage Taken increased by {0}"}),
        ("enchantment-ref", "Damage Resistance Reduced", ["damageResistanceReduced", "assetGuid:2"], {"effectText": "Parry disabled"}),
        ("enchantment-ref", "Regular", ["regular", "assetGuid:3"], {"effectText": None}),
    ):
        upsert_catalogue_item(
            connection,
            {
                "catalogue_id": f"local:{record_type}:{name}",
                "record_type": record_type,
                "display_name": name,
                "raw_identifiers": identifiers,
                "modifier_data": modifier_data,
            },
        )

    [candidate] = inventory_snapshot_owned_candidates(
        tmp_path / "character.cerimal",
        import_run_id="run",
        inventory_items=[{"assetGuid": "1", "enchantmentGuids": ["2", "3"], "enchantmentLevels": [4, 4]}],
        catalogue_asset_guid_items=catalogue_item_asset_guid_index(connection),
        catalogue_asset_guid_enchantments=catalogue_enchantment_asset_guid_index(connection),
    )
    upsert_owned_item(connection, candidate)
    [card] = player_items(connection)["items"]

    assert [(effect["text"], effect["bad"], effect["readable"]) for effect in card["effects"]] == [
        ("Parry disabled", True, True),
        ("One effect that the app cannot read yet", False, False),
    ]


def test_snapshot_modifier_rolls_without_quality_are_not_scored():
    [roll] = save_import_module._snapshot_modifier_rolls(
        {"enchantmentGuids": ["5"], "enchantmentQualities": [None], "enchantmentExaltStacks": [0]},
        {5: {"display_name": "Attack"}},
    )

    assert roll["decodeStatus"] == "owned_roll_not_decoded"
    assert roll["value_text"] is None
    assert "qualityNormalized" not in roll


def test_inventory_snapshot_candidates_store_the_text_of_a_trait(tmp_path):
    item_guid = 1379645004017653480
    trait_guid = 759202433192314993

    [candidate] = inventory_snapshot_owned_candidates(
        tmp_path / "realm.cerimal",
        import_run_id="run",
        inventory_items=[
            {
                "index": 0,
                "itemPath": "PersistentInventories[1].Inventory.Items[0]",
                "assetGuid": str(item_guid),
                "level": 12,
                "rarityNum": 2,
                "durability": 100,
                "stackCount": 1,
                "slotNum": -1,
                "enchantmentGuids": [],
                "enchantmentQualities": [],
                "enchantmentExaltStacks": [],
                "traitGuid": str(trait_guid),
            }
        ],
        catalogue_asset_guid_items=[
            {
                "catalogue_id": "local:item:mad-brambler-drapings",
                "display_name": "Mad Brambler Drapings",
                "category_slug": "armor",
                "asset_guid": item_guid,
            }
        ],
        catalogue_asset_guid_enchantments=[
            {
                "display_name": "Perfect Dodges grant 4 Kinship.",
                "template": "Perfect Dodges grant 4 Kinship.",
                "asset_guid": trait_guid,
                "raw_identifiers": ["poiseDamageIncreased1", "assetGuid:759202433192314993"],
            }
        ],
    )

    assert candidate["raw_fields"]["traitGuid"] == str(trait_guid)
    assert candidate["modifier_rolls"] == [
        {
            "display_name": "Perfect Dodges grant 4 Kinship.",
            "template": "Perfect Dodges grant 4 Kinship.",
            "polarity": "unknown",
            "fixed": True,
            "raw_identifiers": ["poiseDamageIncreased1", "assetGuid:759202433192314993"],
            "source_location": "inventory-trait",
            "value_text": None,
            "currentValue": None,
            "decodeStatus": "owned_roll_not_decoded",
        }
    ]


def test_inventory_snapshot_candidates_mark_generated_activity_rewards_diagnostic(tmp_path):
    item_guid = 379399373590859

    [candidate] = inventory_snapshot_owned_candidates(
        tmp_path / "realm.cerimal",
        import_run_id="run",
        inventory_items=[
            {
                "index": 73,
                "itemPath": "ActivitiesRealmSerializedData.ActivityRewardDistributionPersistentStates.$list0[73].GeneratedRandomRewardEntries.$list0[2].Item",
                "storageKind": "generated_activity_reward",
                "storageLabel": "Bounty/challenge reward - not owned",
                "activityGuid": "123",
                "sourceGuids": ["456"],
                "assetGuid": str(item_guid),
                "level": 12,
                "rarityNum": 2,
                "durability": 100,
                "stackCount": 1,
                "slotNum": -1,
                "enchantmentGuids": [],
                "enchantmentQualities": [],
                "enchantmentExaltStacks": [],
                "traitGuid": "",
            }
        ],
        catalogue_asset_guid_items=[
            {
                "catalogue_id": "local:item:blacksmiths-folly",
                "display_name": "Blacksmith's Folly",
                "category_slug": "weapons",
                "asset_guid": item_guid,
            }
        ],
        catalogue_asset_guid_enchantments=[],
    )

    assert candidate["parser_confidence"] == 0.2
    assert candidate["raw_fields"]["storageKind"] == "generated_activity_reward"
    assert candidate["raw_fields"]["storageLabel"] == "Bounty/challenge reward - not owned"
    assert candidate["raw_fields"]["activityGuid"] == "123"
    assert candidate["raw_fields"]["sourceGuids"] == ["456"]
    assert "not confirmed owned" in candidate["notes"]


def test_inventory_snapshot_candidates_use_item_path_for_owned_instance_identity(tmp_path):
    item_guid = 379399373590859

    candidates = inventory_snapshot_owned_candidates(
        tmp_path / "realm.cerimal",
        import_run_id="run",
        inventory_items=[
            {
                "index": 3,
                "itemPath": "CharacterInventory.Items[3]",
                "assetGuid": str(item_guid),
                "level": 12,
                "rarityNum": 2,
                "durability": 100,
                "stackCount": 1,
                "slotNum": 3,
                "enchantmentGuids": [],
                "enchantmentQualities": [],
                "enchantmentExaltStacks": [],
                "traitGuid": "",
            },
            {
                "index": 3,
                "itemPath": "RealmInventory.Items[3]",
                "assetGuid": str(item_guid),
                "level": 12,
                "rarityNum": 2,
                "durability": 100,
                "stackCount": 1,
                "slotNum": 3,
                "enchantmentGuids": [],
                "enchantmentQualities": [],
                "enchantmentExaltStacks": [],
                "traitGuid": "",
            },
        ],
        catalogue_asset_guid_items=[
            {
                "catalogue_id": "local:item:blacksmiths-folly",
                "display_name": "Blacksmith's Folly",
                "category_slug": "weapons",
                "asset_guid": item_guid,
            }
        ],
        catalogue_asset_guid_enchantments=[],
    )

    assert len(candidates) == 2
    assert candidates[0]["source_location"] == "CharacterInventory.Items[3]"
    assert candidates[1]["source_location"] == "RealmInventory.Items[3]"
    assert candidates[0]["owned_id"] != candidates[1]["owned_id"]


def test_inventory_snapshot_candidates_respect_explicit_zero_index_when_item_path_missing(tmp_path):
    item_guid = 379399373590859

    candidates = inventory_snapshot_owned_candidates(
        tmp_path / "realm.cerimal",
        import_run_id="run",
        inventory_items=[
            {
                "index": 5,
                "assetGuid": str(item_guid),
                "level": 12,
                "rarityNum": 2,
                "durability": 100,
                "stackCount": 1,
                "slotNum": 5,
                "enchantmentGuids": [],
                "enchantmentQualities": [],
                "enchantmentExaltStacks": [],
                "traitGuid": "",
            },
            {
                "index": 0,
                "assetGuid": str(item_guid),
                "level": 12,
                "rarityNum": 2,
                "durability": 100,
                "stackCount": 1,
                "slotNum": 0,
                "enchantmentGuids": [],
                "enchantmentQualities": [],
                "enchantmentExaltStacks": [],
                "traitGuid": "",
            },
        ],
        catalogue_asset_guid_items=[
            {
                "catalogue_id": "local:item:blacksmiths-folly",
                "display_name": "Blacksmith's Folly",
                "category_slug": "weapons",
                "asset_guid": item_guid,
            }
        ],
        catalogue_asset_guid_enchantments=[],
    )

    assert candidates[0]["source_location"] == "Inventory[5]"
    assert candidates[1]["source_location"] == "Inventory[0]"


def test_import_save_files_uses_decoded_cerimal_inventory_snapshot(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    item_guid = 1379645004017653480
    enchantment_guid = 1559287613257208805
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:mad-brambler-drapings",
            "record_type": "item",
            "display_name": "Mad Brambler Drapings",
            "category_slug": "armor",
            "image_path": "assets/catalogue/mad-brambler-drapings.png",
            "raw_identifiers": ["madBramblerDrapings", f"assetGuid:{item_guid}"],
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:enchantment:physical-damage-increased",
            "record_type": "enchantment-ref",
            "display_name": "Physical Damage Increased",
            "category_slug": "enchantments",
            "raw_identifiers": ["physicalDamageIncreased", f"assetGuid:{enchantment_guid}"],
            "modifier_data": {"enchantmentId": "physicalDamageIncreased"},
            "extraction_status": "unity-qdb",
        },
    )
    character = tmp_path / "saves" / "LOCAL_Character_A.cerimal"
    character.parent.mkdir()
    character.write_bytes(
        _doc(
            _inventory_schema(),
            b"\x00",
            b"\x02"
            + b"\x08\x00\x00\x00"
            + struct.pack("<I", 1)
            + b"\x0a"
            + item_guid.to_bytes(8, "little")
            + struct.pack("<ii", 12, 2)
            + struct.pack("<ii", 75, 1)
            + b"\x0a"
            + enchantment_guid.to_bytes(8, "little")
            + (9223325240971522048).to_bytes(8, "little")
            + struct.pack("<i", 4)
            + (0).to_bytes(8, "little")
            + struct.pack("<i", 3),
        )
    )

    result = import_save_files(connection, tmp_path / "imports", [character])

    assert result["ownedCandidates"] == 1
    [row] = search_owned_items(connection, "Mad Brambler", limit=10)
    assert row["parser_confidence"] == 0.95
    assert row["display"]["itemLevel"]["displayText"] == "Item Level 12"
    assert row["display"]["itemState"]["displayText"] == "Plagued"
    assert row["display"]["stats"]["values"] == {"durability": 75, "stackCount": 1, "slot": 3}
    assert row["modifier_rolls"][0]["qualityNormalized"] == 0.5


def test_load_cerimal_dictionary_falls_back_to_main_repo_from_linked_worktree(tmp_path, monkeypatch):
    monkeypatch.delenv("WICKED_CERIMAL_ZSTD_DICT", raising=False)
    repository_root = tmp_path / "app"
    dictionary_path = repository_root / "data" / "private" / "cerimal_zstd.dict"
    dictionary_path.parent.mkdir(parents=True)
    dictionary_path.write_bytes(b"worktree-shared-dictionary")
    imports_root = repository_root / ".worktrees" / "import-fix" / "data" / "imports"
    imports_root.mkdir(parents=True)

    assert save_import_module._load_cerimal_dictionary(imports_root) == b"worktree-shared-dictionary"


def test_decoded_cerimal_inventory_candidates_use_zstd_dictionary(tmp_path):
    item_guid = 469638929948347920
    dictionary = b"wicked-dictionary" * 512
    compression_dict = zstd.ZstdCompressionDict(dictionary)
    payload = (
        b"\x00"
        + b"\x02"
        + b"\x02"
        + b"\x01"
        + item_guid.to_bytes(8, "little")
        + struct.pack("<ii", 3, 9)
        + struct.pack("<ii", 2, 88)
    )
    compressed = zstd.ZstdCompressor(dict_data=compression_dict).compress(payload)
    source = tmp_path / "realm.cerimal"
    source.write_bytes(_doc(_realm_inventory_schema(), b"", compressed, compression=1))

    [candidate] = parse_decoded_cerimal_inventory_candidates(
        source,
        import_run_id="run",
        catalogue_asset_guid_items=[
            {
                "catalogue_id": "local:item:realm-thing",
                "display_name": "Realm Thing",
                "category_slug": "resources",
                "asset_guid": item_guid,
            }
        ],
        catalogue_asset_guid_enchantments=[],
        cerimal_dictionary=dictionary,
    )

    assert candidate["source_location"] == "RealmInventory.Items[0]"
    assert candidate["raw_fields"]["itemLevel"]["value"] == 9
    assert candidate["raw_fields"]["itemState"]["value"] == "legendary"
    assert candidate["raw_fields"]["stats"]["values"] == {"durability": 88, "stackCount": 2}


def test_manual_import_rejects_non_cerimal_upload_before_scratch_write(tmp_path):
    settings = AppSettings(data_root=tmp_path / "data")
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/imports/manual",
        files=[("files", ("not-a-save.txt", b"\x00weapon_sword_iron\x00", "application/octet-stream"))],
    )

    assert response.status_code == 400
    assert ".cerimal" in response.json()["detail"]
    assert not list((tmp_path / "data" / "scratch").iterdir())


def test_manual_import_rejects_account_settings_and_keeps_nothing(tmp_path):
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))

    response = client.post(
        "/api/imports/manual",
        files=[("files", ("AccountSettings.cerimal", b"CERIMAL", "application/octet-stream"))],
    )

    assert response.status_code == 400
    assert "Character or Realm" in response.json()["detail"]
    assert not list((tmp_path / "data").rglob("*AccountSettings*"))


def test_manual_import_rejects_path_like_upload_names_before_scratch_write(tmp_path):
    unsafe_names = [
        "../LOCAL_Character_A.cerimal",
        "..\\LOCAL_Character_A.cerimal",
        "/tmp/LOCAL_Character_A.cerimal",
        "C:\\saves\\LOCAL_Character_A.cerimal",
        "nested/LOCAL_Character_A.cerimal",
        "nested\\LOCAL_Character_A.cerimal",
    ]

    for index, unsafe_name in enumerate(unsafe_names):
        settings = AppSettings(data_root=tmp_path / f"case-{index}" / "data")
        client = TestClient(create_app(settings))

        response = client.post(
            "/api/imports/manual",
            files=[("files", (unsafe_name, b"\x00weapon_sword_iron\x00", "application/octet-stream"))],
        )

        assert response.status_code == 400
        assert "filename" in response.json()["detail"]
        assert not list((settings.data_root / "scratch").iterdir())


def test_manual_import_rejects_oversized_upload_before_processing(tmp_path):
    settings = AppSettings(data_root=tmp_path / "data")
    client = TestClient(create_app(settings))
    oversized_save = b"x" * 25_000_001

    response = client.post(
        "/api/imports/manual",
        files=[("files", ("LOCAL_Character_A.cerimal", oversized_save, "application/octet-stream"))],
    )

    assert response.status_code == 413
    assert "25 MB" in response.json()["detail"]
    assert _names(client.app.state.database) == []
    assert not list((tmp_path / "data" / "scratch").iterdir())


def test_manual_import_keeps_same_filename_uploads_distinct(tmp_path):
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))
    _add_sword_and_clay(client.app.state.database)

    response = client.post(
        "/api/imports/manual",
        files=[
            ("files", ("LOCAL_Character_A.cerimal", _save(SWORD), "application/octet-stream")),
            ("files", ("LOCAL_Character_A.cerimal", _save(CLAY), "application/octet-stream")),
        ],
    )

    assert response.status_code == 200
    clay, sword = search_owned_items(client.app.state.database, "")
    assert (clay["catalogue_display_name"], sword["catalogue_display_name"]) == ("Clay", "Iron Sword")
    assert clay["source_file_copy"] != sword["source_file_copy"]


def test_saves_are_listed_chosen_and_read(tmp_path):
    save_root = tmp_path / "DataStore"
    active_build = save_root / "100"
    inactive_build = save_root / "99"
    active_build.mkdir(parents=True)
    inactive_build.mkdir(parents=True)
    character = active_build / "LOCAL_Character_A.cerimal"
    realm = active_build / "LOCAL_Realm_A.cerimal"
    outside_character = inactive_build / "LOCAL_Character_Old.cerimal"
    character.write_bytes(_save(SWORD))
    realm.write_bytes(_save(CLAY))
    outside_character.write_bytes(_save(SWORD))
    os.utime(character, (200, 200))
    os.utime(realm, (300, 300))
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data", save_root=save_root)))
    _add_sword_and_clay(client.app.state.database)

    candidates = client.get("/api/saves/candidates")
    rejected_select = client.post("/api/imports/select", json={"characterPath": str(outside_character)})
    selected_import = client.post(
        "/api/imports/select",
        json={"characterPath": str(character), "realmPath": str(realm)},
    )
    auto_import = client.post("/api/imports/auto")

    assert candidates.status_code == 200
    assert candidates.json()["buildDir"] == str(active_build)
    assert candidates.json()["selected"] == {"characterPath": str(character), "realmPath": str(realm)}
    assert rejected_select.status_code == 400
    assert "active build" in rejected_select.json()["detail"]
    assert selected_import.status_code == 200
    assert selected_import.json()["ownedCandidates"] == 2
    assert auto_import.status_code == 200
    assert auto_import.json()["ownedCandidates"] == 2
    assert _names(client.app.state.database) == ["Clay", "Iron Sword"]


def test_only_the_newest_copy_of_a_save_is_kept(tmp_path):
    build = tmp_path / "DataStore" / "100"
    copies = tmp_path / "data" / "imports" / "save"
    build.mkdir(parents=True)
    copies.mkdir(parents=True)
    (build / "LOCAL_Character_A.cerimal").write_bytes(_save(SWORD))
    (build / "LOCAL_Realm_A.cerimal").write_bytes(_save(CLAY))
    older = {"LOCAL_Character_A.cerimal", "LOCAL_Character_A-0123456789ab.cerimal", "LOCAL_Realm_A-0123456789ab-2.cerimal"}
    foreign = {"notes.txt", "LOCAL_Character_A - Copy.cerimal", "LOCAL_Character_B.cerimal", "LOCAL_Character_A-backup.cerimal"}
    for name in older | foreign:
        (copies / name).write_bytes(b"older")
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data", save_root=tmp_path / "DataStore")))
    _add_sword_and_clay(client.app.state.database)

    for _ in range(2):
        assert client.post("/api/imports/auto").status_code == 200

    used = {Path(item["source_file_copy"]) for item in search_owned_items(client.app.state.database, "")}
    assert len(used) == 2
    assert set(copies.iterdir()) == used | {copies / name for name in foreign}
    assert {path.read_bytes() for path in used} == {_save(SWORD), _save(CLAY)}
    assert {path.name for path in build.iterdir()} == {"LOCAL_Character_A.cerimal", "LOCAL_Realm_A.cerimal"}

    (build / "LOCAL_Realm_A.cerimal").write_bytes(b"no save")

    assert client.post("/api/imports/auto").status_code == 422
    assert set(copies.iterdir()) == used | {copies / name for name in foreign}


def test_a_followed_save_without_items_keeps_the_items_and_their_copy(tmp_path, monkeypatch):
    followers = []
    monkeypatch.setattr(api_module, "Updates", lambda **parts: followers.append(parts) or Updates(**parts))
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))
    _add_sword_and_clay(client.app.state.database)
    save = tmp_path / "LOCAL_Character_A.cerimal"
    read_saves = followers[0]["read_saves"]
    save.write_bytes(_save(SWORD))
    read_saves([save])
    read_saves([save])

    save.write_bytes(_save())
    with pytest.raises(ValueError, match="no readable items"):
        read_saves([save])

    [copy] = (tmp_path / "data").rglob("*.cerimal")
    assert copy.read_bytes() == _save(SWORD)
    assert [item["source_file_copy"] for item in search_owned_items(client.app.state.database, "")] == [str(copy)]


def test_an_uploaded_save_leaves_one_copy(tmp_path):
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))
    _add_sword_and_clay(client.app.state.database)

    for _ in range(2):
        upload = [("files", ("LOCAL_Character_A.cerimal", _save(SWORD), "application/octet-stream"))]
        assert client.post("/api/imports/manual", files=upload).status_code == 200

    [copy] = (tmp_path / "data").rglob("*.cerimal")
    assert [item["source_file_copy"] for item in search_owned_items(client.app.state.database, "")] == [str(copy)]


def test_uploads_that_version_1_kept_are_removed(tmp_path):
    uploads = tmp_path / "data" / "scratch" / "manual-save-imports"
    for name in ("first/001-LOCAL_Character_A.cerimal", "second/001-LOCAL_Character_A.cerimal", "second/notes.txt"):
        (uploads / name).parent.mkdir(parents=True, exist_ok=True)
        (uploads / name).write_bytes(b"x")

    create_app(AppSettings(data_root=tmp_path / "data"))

    assert [path.name for path in uploads.rglob("*")] == ["second", "notes.txt"]


def test_the_player_is_told_that_a_save_cannot_be_read(tmp_path):
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data")))

    response = client.post("/api/imports/manual", files=[("files", ("Realm_A.cerimal", b"no save", "application/octet-stream"))])

    assert response.status_code == 422
    assert "Realm_A.cerimal cannot be read" in response.json()["detail"]


@pytest.mark.parametrize(("world_events", "expected"), [({900: 0}, [2]), ({900: 1}, [1, 2])], ids=["closed", "open"])
def test_goods_of_a_closed_shop_are_not_imported(tmp_path, monkeypatch, world_events, expected):
    hat = {"assetGuid": "1", "itemPath": "Shop.Items[0]", "storageKind": "vendor_stock", "activityGuid": "10"}
    thumb = {"assetGuid": "2", "itemPath": "RealmInventory.Items[0]"}
    source = tmp_path / "realm.cerimal"
    source.write_bytes(b"")
    monkeypatch.setattr(save_import_module, "parse_cerimal_documents", lambda content: ["document"])
    monkeypatch.setattr(save_import_module, "realm_progress_from_cerimal_document", lambda *args: ({}, world_events))
    monkeypatch.setattr(save_import_module, "inventory_snapshots_from_cerimal_document", lambda *args: [hat, thumb])

    candidates = parse_decoded_cerimal_inventory_candidates(
        source,
        import_run_id="run",
        catalogue_asset_guid_items=[
            {"catalogue_id": f"local:item:{name}", "display_name": name, "category_slug": "helmets", "asset_guid": guid}
            for guid, name in ((1, "Hat"), (2, "Thumb"))
        ],
        catalogue_asset_guid_enchantments=[],
        merchants=Merchants(activity_names={10: "irmgardLevel1RestockActivity"}, first_talks={10: [[900, 1]]}),
    )

    assert sorted(candidate["raw_fields"]["asset_guid"] for candidate in candidates) == expected
