from __future__ import annotations

import os
import struct

import pytest
import zstandard as zstd
from fastapi.testclient import TestClient

from app.wicked_app import save_import as save_import_module
from app.wicked_app.api import create_app
from app.wicked_app.database import (
    connect_database,
    initialize_database,
    search_owned_items,
    upsert_catalogue_item,
    upsert_owned_item,
)
from app.wicked_app.merchants import Merchants
from app.wicked_app.save_import import (
    import_save_files,
    inventory_snapshot_owned_candidates,
    parse_decoded_cerimal_inventory_candidates,
    parse_owned_item_candidates,
)
from app.wicked_app.settings import AppSettings
from tests.wicked_app.test_cerimal import _doc, _inventory_schema, _realm_inventory_schema


def test_parse_owned_item_candidates_extracts_item_like_tokens_from_copied_save_bytes(tmp_path):
    copied_save = tmp_path / "LOCAL_Character_A.cerimal"
    copied_save.write_bytes(b"\x00weapon_sword_iron\x00noise\x00item_resource_clay\x00")

    candidates = parse_owned_item_candidates(copied_save, import_run_id="import:test")

    identifiers = {candidate["raw_identifiers"][0] for candidate in candidates}
    assert {"weapon_sword_iron", "item_resource_clay"}.issubset(identifiers)
    assert "noise" not in identifiers
    assert all(candidate["import_run_id"] == "import:test" for candidate in candidates)
    assert all(candidate["parser_confidence"] < 0.5 for candidate in candidates)
    assert all("raw token probe" in candidate["notes"] for candidate in candidates)


def test_import_save_files_copies_sources_stores_owned_items_and_matches_catalogue(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:weapon-sword-iron",
            "record_type": "raw-local-candidate",
            "display_name": "Iron Sword",
            "category_slug": "weapons",
            "raw_identifiers": ["weapon_sword_iron"],
            "extraction_status": "raw-candidate",
        },
    )
    character = tmp_path / "saves" / "LOCAL_Character_A.cerimal"
    realm = tmp_path / "saves" / "LOCAL_Realm_A.cerimal"
    character.parent.mkdir()
    character_bytes = b"\x00weapon_sword_iron\x00"
    realm_bytes = b"\x00item_resource_clay\x00"
    character.write_bytes(character_bytes)
    realm.write_bytes(realm_bytes)

    result = import_save_files(connection, tmp_path / "imports", [character, realm])

    assert result["importRunId"]
    assert len(result["copied"]) == 2
    assert result["ownedCandidates"] == 2
    assert character.read_bytes() == character_bytes
    assert realm.read_bytes() == realm_bytes
    copied_paths = [copied["copiedPath"] for copied in result["copied"]]
    assert all(str(tmp_path / "imports" / "save") in copied_path for copied_path in copied_paths)

    weapon_rows = search_owned_items(connection, "weapon_sword_iron", limit=10, include_diagnostics=True)
    weapon_display_rows = search_owned_items(connection, "Iron Sword", limit=10)
    weapon_display_diagnostic_rows = search_owned_items(connection, "Iron Sword", limit=10, include_diagnostics=True)
    clay_rows = search_owned_items(connection, "item_resource_clay", limit=10, include_diagnostics=True)
    assert weapon_rows[0]["catalogue_id"] == "local:weapon-sword-iron"
    assert weapon_rows[0]["raw_identifiers"] == ["weapon_sword_iron"]
    assert weapon_display_rows == []
    assert weapon_display_diagnostic_rows[0]["owned_id"] == weapon_rows[0]["owned_id"]
    assert weapon_display_diagnostic_rows[0]["catalogue_display_name"] == "Iron Sword"
    assert clay_rows[0]["catalogue_id"] is None
    assert clay_rows[0]["raw_identifiers"] == ["item_resource_clay"]


def test_import_save_files_warns_when_cerimal_dictionary_is_missing(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    character = tmp_path / "saves" / "LOCAL_Character_A.cerimal"
    character.parent.mkdir()
    character.write_bytes(b"CERIMAL-not-a-full-fixture")

    result = import_save_files(connection, tmp_path / "imports", [character])

    assert result["decoder"]["cerimalDictionaryLoaded"] is False
    assert "dictionary" in result["warnings"][0].lower()


def test_import_save_files_keeps_matched_raw_token_probes_diagnostic_by_default(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:weapon-sword-iron",
            "record_type": "raw-local-candidate",
            "display_name": "Iron Sword",
            "category_slug": "weapons",
            "raw_identifiers": ["weapon_sword_iron"],
            "extraction_status": "raw-candidate",
        },
    )
    character = tmp_path / "saves" / "LOCAL_Character_A.cerimal"
    character.parent.mkdir()
    character.write_bytes(b"\x00weapon_sword_iron\x00")

    import_save_files(connection, tmp_path / "imports", [character])

    assert search_owned_items(connection, "Iron Sword", limit=10) == []
    diagnostic_rows = search_owned_items(connection, "Iron Sword", limit=10, include_diagnostics=True)
    assert len(diagnostic_rows) == 1
    assert diagnostic_rows[0]["catalogue_id"] == "local:weapon-sword-iron"
    assert diagnostic_rows[0]["parser_confidence"] == 0.1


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
    lookup_caches: list[object] = []

    def recording_upsert(connection, item, *, commit=True, lookup_cache=None):
        commit_flags.append(commit)
        lookup_caches.append(lookup_cache)
        return upsert_owned_item(connection, item, commit=commit, lookup_cache=lookup_cache)

    monkeypatch.setattr(save_import_module, "parse_decoded_cerimal_inventory_candidates", fake_decoded_candidates)
    monkeypatch.setattr(save_import_module, "parse_catalogued_asset_ref_candidates", lambda *args, **kwargs: [])
    monkeypatch.setattr(save_import_module, "upsert_owned_item", recording_upsert)

    result = import_save_files(connection, tmp_path / "imports", [character])

    assert result["ownedCandidates"] == 2
    assert commit_flags == [False, False]
    assert all(cache is not None for cache in lookup_caches)
    assert connection.execute("select count(*) from owned_items").fetchone()[0] == 2


def test_import_save_files_keeps_equipment_asset_ref_probes_diagnostic_until_decoded(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    asset_guid = 982731936155127218
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:boarskin-tusk",
            "record_type": "item",
            "display_name": "Boarskin Tusk",
            "category_slug": "weapons",
            "image_path": "assets/catalogue/boarskin-tusk.png",
            "raw_identifiers": ["boarskinTusk", f"assetGuid:{asset_guid}"],
            "extraction_status": "unity-qdb",
        },
    )
    character = tmp_path / "saves" / "LOCAL_Character_A.cerimal"
    character.parent.mkdir()
    character.write_bytes(b"CERIMAL" + asset_guid.to_bytes(8, "little") + b"\x00noise")

    result = import_save_files(connection, tmp_path / "imports", [character])

    assert result["ownedCandidates"] == 1
    assert search_owned_items(connection, "Boarskin", limit=10) == []
    rows = search_owned_items(connection, "Boarskin", limit=10, include_diagnostics=True)
    assert len(rows) == 1
    assert rows[0]["catalogue_id"] == "local:item:boarskin-tusk"
    assert rows[0]["catalogue_display_name"] == "Boarskin Tusk"
    assert rows[0]["catalogue_image_path"] == "assets/catalogue/boarskin-tusk.png"
    assert rows[0]["parser_confidence"] == 0.45
    assert rows[0]["source_location"].startswith("assetGuid@byte:")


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
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:enchantment:physical-damage-increased",
            "record_type": "enchantment-ref",
            "display_name": "Physical Damage Increased",
            "category_slug": "enchantments",
            "raw_identifiers": ["physicalDamageIncreased", "assetGuid:1559287613257208805"],
            "modifier_data": {"enchantmentId": "physicalDamageIncreased"},
            "extraction_status": "unity-qdb",
        },
    )
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:modifier:physical-damage-increased",
            "record_type": "enhancement",
            "display_name": "Physical Damage increased by (3% - 10%)",
            "category_slug": "enchantments",
            "raw_identifiers": ["physicalDamageIncreasedModifierA"],
            "modifier_data": {
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["physicalDamageIncreased"],
                "range": {"min": 5, "max": 10},
                "valueKind": "percent",
            },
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
                "catalogue_id": "local:enchantment:physical-damage-increased",
                "display_name": "Physical Damage Increased",
                "asset_guid": enchantment_guid,
                "enchantment_id": "physicalDamageIncreased",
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
    assert row["display"]["modifiers"][0]["displayText"] == "8% (range 5%-10%)"


def test_snapshot_modifier_rolls_use_the_link_table():
    save_guid = 2760465371861477670
    local_modifier_guid = 3175340243274484125

    rolls = save_import_module._snapshot_modifier_rolls(
        {
            "enchantmentGuids": [str(save_guid)],
            "enchantmentQualities": ["14757507847240417280"],
            "enchantmentExaltStacks": [0],
        },
        {},
        {
            save_guid: {
                "catalogue_id": "local:modifier:durability-increased-modifier-a",
                "display_name": "Durability increased by {0}",
                "template": "Durability increased by {0}",
                "asset_guid": local_modifier_guid,
                "raw_identifiers": [f"assetGuid:{local_modifier_guid}"],
                "modifierSubtype": "enchantment",
                "linkedEnchantmentRefs": ["durabilityIncreased"],
            }
        },
    )

    assert len(rolls) == 1
    assert rolls[0]["catalogue_id"] == "local:modifier:durability-increased-modifier-a"
    assert rolls[0]["enhancement_id"] == "durabilityIncreased"
    assert rolls[0]["display_name"] == "Durability increased by {0}"


def test_snapshot_modifier_rolls_without_quality_are_not_scored():
    [roll] = save_import_module._snapshot_modifier_rolls(
        {"enchantmentGuids": ["5"], "enchantmentQualities": [None], "enchantmentExaltStacks": [0]},
        {5: {"catalogue_id": "local:enchantment:attack", "display_name": "Attack"}},
        {},
    )

    assert roll["decodeStatus"] == "owned_roll_not_decoded"
    assert roll["value_text"] is None
    assert "qualityNormalized" not in roll


def test_inventory_snapshot_candidates_store_decoded_trait_as_facet(tmp_path):
    item_guid = 1379645004017653480
    trait_guid = 759202433192314993

    [candidate] = inventory_snapshot_owned_candidates(
        tmp_path / "realm.cerimal",
        import_run_id="run",
        inventory_items=[
            {
                "index": 0,
                "itemPath": "PersistentItemInstance@byte:41382",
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
                "catalogue_id": "local:enchantment:poise-damage-increased1",
                "display_name": "Poise Damage Increased1",
                "asset_guid": trait_guid,
                "enchantment_id": "poiseDamageIncreased1",
                "raw_identifiers": ["poiseDamageIncreased1", "assetGuid:759202433192314993"],
            }
        ],
    )

    assert candidate["raw_fields"]["traitGuid"] == str(trait_guid)
    assert candidate["modifier_rolls"] == [
        {
            "catalogue_id": "local:enchantment:poise-damage-increased1",
            "enhancement_id": "poiseDamageIncreased1",
            "display_name": "Poise Damage Increased1",
            "template": None,
            "range": None,
            "valueKind": None,
            "modifierSubtype": "facet",
            "facetEffects": None,
            "linkedEnchantmentRefs": None,
            "raw_identifiers": ["poiseDamageIncreased1", "assetGuid:759202433192314993"],
            "source_location": "inventory-trait",
            "value_text": None,
            "currentValue": None,
            "decodeStatus": "decoded",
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


def test_import_save_files_keeps_asset_probe_for_partially_decoded_realm(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    decoded_guid = 469638929948347920
    fallback_guid = 145050438693965008
    for guid, slug, name in [
        (decoded_guid, "decoded-thing", "Decoded Thing"),
        (fallback_guid, "fallback-thing", "Fallback Thing"),
    ]:
        upsert_catalogue_item(
            connection,
            {
                "catalogue_id": f"local:item:{slug}",
                "record_type": "item",
                "display_name": name,
                "category_slug": "resources",
                "image_path": f"assets/catalogue/{slug}.png",
                "raw_identifiers": [slug, f"assetGuid:{guid}"],
                "extraction_status": "unity-qdb",
            },
        )
    realm = tmp_path / "saves" / "LOCAL_Realm_A.cerimal"
    realm.parent.mkdir()
    realm.write_bytes(
        _doc(
            _realm_inventory_schema(),
            b"\x00",
            b"\x02"
            + b"\x02"
            + b"\x01"
            + decoded_guid.to_bytes(8, "little")
            + struct.pack("<ii", 3, 9)
            + struct.pack("<ii", 2, 88)
            + fallback_guid.to_bytes(8, "little"),
        )
    )

    import_save_files(connection, tmp_path / "imports", [realm])

    assert search_owned_items(connection, "Decoded Thing", limit=10)[0]["parser_confidence"] == 0.95
    assert search_owned_items(connection, "Fallback Thing", limit=10) == []
    [fallback_row] = search_owned_items(connection, "Fallback Thing", limit=10, include_diagnostics=True)
    assert fallback_row["parser_confidence"] == 0.65
    assert fallback_row["trust_status"] == "diagnostic"


def test_import_save_files_decodes_scanned_persistent_item_instances(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    scanned_guid = 145050438693965008
    upsert_catalogue_item(
        connection,
        {
            "catalogue_id": "local:item:scanned-thing",
            "record_type": "item",
            "display_name": "Scanned Thing",
            "category_slug": "resources",
            "image_path": "assets/catalogue/scanned-thing.png",
            "raw_identifiers": ["scanned-thing", f"assetGuid:{scanned_guid}"],
            "extraction_status": "unity-qdb",
        },
    )
    realm = tmp_path / "saves" / "LOCAL_Realm_A.cerimal"
    realm.parent.mkdir()
    realm.write_bytes(
        _doc(
            _realm_inventory_schema(),
            b"\x00",
            b"\x02"
            + b"\x02"
            + b"\x00"
            + scanned_guid.to_bytes(8, "little")
            + struct.pack("<ii", 3, 11)
            + struct.pack("<ii", 4, 67),
        )
    )

    import_save_files(connection, tmp_path / "imports", [realm])

    assert search_owned_items(connection, "Scanned Thing", limit=10) == []
    [row] = search_owned_items(connection, "Scanned Thing", limit=10, include_diagnostics=True)
    assert row["parser_confidence"] == 0.4
    assert row["trust_status"] == "diagnostic"
    assert row["source_location"].startswith("PersistentItemInstance@byte:")
    assert row["display"]["itemLevel"]["displayText"] == "Item Level 11"
    assert row["display"]["stats"]["values"] == {"durability": 67, "stackCount": 4}


def test_import_save_files_is_idempotent_for_same_unchanged_source(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    character = tmp_path / "saves" / "LOCAL_Character_A.cerimal"
    character.parent.mkdir()
    character.write_bytes(b"\x00weapon_sword_iron\x00")

    first = import_save_files(connection, tmp_path / "imports", [character])
    second = import_save_files(connection, tmp_path / "imports", [character])

    assert first["ownedCandidates"] == 1
    assert second["ownedCandidates"] == 1
    weapon_rows = search_owned_items(connection, "weapon_sword_iron", limit=10, include_diagnostics=True)
    assert len(weapon_rows) == 1
    assert weapon_rows[0]["import_run_id"] == second["importRunId"]


def test_import_save_files_replaces_previous_owned_snapshot(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)
    saves = tmp_path / "saves"
    saves.mkdir()
    first = saves / "LOCAL_Character_A.cerimal"
    second = saves / "LOCAL_Character_B.cerimal"
    first.write_bytes(b"\x00weapon_sword_iron\x00")
    second.write_bytes(b"\x00item_resource_clay\x00")

    import_save_files(connection, tmp_path / "imports", [first])
    import_save_files(connection, tmp_path / "imports", [second])

    assert search_owned_items(connection, "weapon_sword_iron", limit=10, include_diagnostics=True) == []
    assert len(search_owned_items(connection, "item_resource_clay", limit=10, include_diagnostics=True)) == 1


def test_manual_import_rejects_non_cerimal_upload_before_scratch_write(tmp_path):
    settings = AppSettings(data_root=tmp_path / "data")
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/imports/manual",
        files=[("files", ("not-a-save.txt", b"\x00weapon_sword_iron\x00", "application/octet-stream"))],
    )

    assert response.status_code == 400
    assert ".cerimal" in response.json()["detail"]
    scratch_root = tmp_path / "data" / "scratch" / "manual-save-imports"
    assert not scratch_root.exists() or list(scratch_root.rglob("*")) == []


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
        scratch_root = settings.data_root / "scratch" / "manual-save-imports"
        assert not scratch_root.exists() or list(scratch_root.rglob("*")) == []


def _owned(client, text):
    return search_owned_items(client.app.state.database, text, include_diagnostics=True)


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
    assert _owned(client, "weapon") == []
    scratch_root = tmp_path / "data" / "scratch" / "manual-save-imports"
    assert not scratch_root.exists() or not any(path.is_file() for path in scratch_root.rglob("*"))


def test_manual_import_keeps_same_filename_uploads_distinct(tmp_path):
    settings = AppSettings(data_root=tmp_path / "data")
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/imports/manual",
        files=[
            ("files", ("LOCAL_Character_A.cerimal", b"\x00weapon_sword_iron\x00", "application/octet-stream")),
            ("files", ("LOCAL_Character_A.cerimal", b"\x00item_resource_clay\x00", "application/octet-stream")),
        ],
    )

    assert response.status_code == 200
    assert response.json()["ownedCandidates"] == 2
    weapon_rows = _owned(client, "weapon_sword_iron")
    clay_rows = _owned(client, "item_resource_clay")
    assert len(weapon_rows) == 1
    assert len(clay_rows) == 1
    assert weapon_rows[0]["source_file_copy"] != clay_rows[0]["source_file_copy"]


def test_saves_are_listed_chosen_and_read(tmp_path):
    save_root = tmp_path / "DataStore"
    active_build = save_root / "100"
    inactive_build = save_root / "99"
    active_build.mkdir(parents=True)
    inactive_build.mkdir(parents=True)
    character = active_build / "LOCAL_Character_A.cerimal"
    realm = active_build / "LOCAL_Realm_A.cerimal"
    outside_character = inactive_build / "LOCAL_Character_Old.cerimal"
    character.write_bytes(b"\x00weapon_sword_iron\x00")
    realm.write_bytes(b"\x00item_resource_clay\x00")
    outside_character.write_bytes(b"\x00weapon_old\x00")
    os.utime(character, (200, 200))
    os.utime(realm, (300, 300))
    settings = AppSettings(data_root=tmp_path / "data", save_root=save_root)
    client = TestClient(create_app(settings))

    candidates = client.get("/api/saves/candidates")
    rejected_select = client.post("/api/imports/select", json={"characterPath": str(outside_character)})
    selected_import = client.post(
        "/api/imports/select",
        json={"characterPath": str(character), "realmPath": str(realm)},
    )
    auto_import = client.post("/api/imports/auto")
    weapon_search = _owned(client, "weapon_sword_iron")

    assert candidates.status_code == 200
    assert candidates.json()["buildDir"] == str(active_build)
    assert candidates.json()["selected"] == {"characterPath": str(character), "realmPath": str(realm)}
    assert rejected_select.status_code == 400
    assert "active build" in rejected_select.json()["detail"]
    assert selected_import.status_code == 200
    assert selected_import.json()["ownedCandidates"] == 2
    assert auto_import.status_code == 200
    assert auto_import.json()["ownedCandidates"] == 2
    assert len(weapon_search) == 1
    assert "raw token probe" in weapon_search[0]["notes"]


@pytest.mark.parametrize(("world_events", "expected"), [({900: 0}, [2]), ({900: 1}, [1, 2])], ids=["closed", "open"])
def test_goods_of_a_closed_shop_are_not_imported(tmp_path, monkeypatch, world_events, expected):
    hat = {"assetGuid": "1", "itemPath": "Shop.Items[0]", "storageKind": "vendor_stock", "activityGuid": "10"}
    thumb = {"assetGuid": "2", "itemPath": "RealmInventory.Items[0]"}
    source = tmp_path / "realm.cerimal"
    source.write_bytes(b"")
    monkeypatch.setattr(save_import_module, "parse_cerimal_documents", lambda content: ["document"])
    monkeypatch.setattr(save_import_module, "realm_progress_from_cerimal_document", lambda *args: ({}, world_events))
    monkeypatch.setattr(save_import_module, "inventory_snapshots_from_cerimal_document", lambda *args: [hat, thumb])
    monkeypatch.setattr(save_import_module, "persistent_item_snapshots_from_cerimal_document", lambda *args: [{**hat, "itemPath": "PersistentItemInstance@byte:12"}])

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
