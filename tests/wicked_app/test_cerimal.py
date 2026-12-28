from __future__ import annotations

import struct
from types import SimpleNamespace

import pytest
import zstandard as zstd

from app.wicked_app import cerimal as cerimal_module
from app.wicked_app.cerimal import (
    inventory_snapshots_from_cerimal_document,
    parse_cerimal_documents,
    parse_cerimal_documents,
    persistent_item_snapshots_from_cerimal_document,
)


def _doc(schema: bytes, backrefs: bytes, content: bytes, *, compression: int = 0) -> bytes:
    header = b"CERIMAL" + bytes([3]) + struct.pack("<IIIQ", len(schema), len(backrefs) + len(content), compression, 0)
    return header + schema + backrefs + content


def _u7(value: int) -> bytes:
    parts = []
    while value >= 0x80:
        parts.append((value & 0x7F) | 0x80)
        value >>= 7
    parts.append(value)
    return bytes(parts)


def _schema_with_root(guid: bytes, name: str) -> bytes:
    type_record = struct.pack("<III", 28, 0, 0) + guid
    names = _u7(len(name)) + name.encode("utf-8")
    root_type_ref = bytes([0x03]) + guid
    return struct.pack("<IIII", 1, len(type_record), 1, len(names)) + type_record + names + root_type_ref


def _name(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return bytes([len(encoded)]) + encoded


def _primitive(index: int) -> bytes:
    return bytes([(index << 3) | 0])


def _array(element: bytes) -> bytes:
    return b"\x09" + element


def _named(guid: bytes) -> bytes:
    return b"\x03" + guid


def _typedef(guid: bytes, name: str, kind: int, members: bytes, member_count: int) -> tuple[bytes, bytes]:
    flags = kind | (member_count << 8)
    record = struct.pack("<III", len(members), flags, 0) + guid + members
    return record, _u7(len(name)) + name.encode("utf-8")


def _field(name: str, type_ref: bytes) -> bytes:
    return b"\x02" + _name(name) + type_ref


def _struct_field(name: str, type_ref: bytes) -> bytes:
    return _name(name) + type_ref


def _inventory_schema() -> bytes:
    root = bytes.fromhex("00000000000000000000000000000001")
    entry = bytes.fromhex("00000000000000000000000000000002")
    item = bytes.fromhex("00000000000000000000000000000003")
    asset_ref = bytes.fromhex("00000000000000000000000000000004")
    durability = bytes.fromhex("00000000000000000000000000000005")
    stack = bytes.fromhex("00000000000000000000000000000006")
    enchantment_box = bytes.fromhex("00000000000000000000000000000007")
    enchantment_value = bytes.fromhex("00000000000000000000000000000008")
    enchantment_entry = bytes.fromhex("00000000000000000000000000000009")
    trait = bytes.fromhex("0000000000000000000000000000000a")
    customization = bytes.fromhex("0000000000000000000000000000000b")
    gender = bytes.fromhex("0000000000000000000000000000000c")
    records = []
    names = []
    for record, name in [
        _typedef(
            root,
            "Quantum.CharacterContents",
            0,
            _field("Customization", _named(customization)) + _field("Inventory", _array(_named(entry))),
            2,
        ),
        _typedef(entry, "InventoryEntry", 1, _struct_field("Item", _named(item)) + _struct_field("Slot", _primitive(5)), 2),
        _typedef(
            item,
            "PersistentItem",
            1,
            _struct_field("ItemData", _named(asset_ref))
            + _struct_field("Level", _primitive(5))
            + _struct_field("Rarity", _primitive(5))
            + _struct_field("Durability", _named(durability))
            + _struct_field("Stack", _named(stack))
            + _struct_field("Enchantment", _named(enchantment_box)),
            6,
        ),
        _typedef(asset_ref, "AssetRef", 1, _struct_field("Id", _primitive(18)), 1),
        _typedef(durability, "Durability", 1, _struct_field("Durability", _primitive(5)), 1),
        _typedef(stack, "Stack", 1, _struct_field("Count", _primitive(5)), 1),
        _typedef(enchantment_box, "EnchantmentBox", 1, _struct_field("value", _named(enchantment_value)), 1),
        _typedef(
            enchantment_value,
            "EnchantmentValue",
            1,
            _struct_field("Enchantment", _array(_named(enchantment_entry)))
            + _struct_field("Trait", _named(trait)),
            2,
        ),
        _typedef(
            enchantment_entry,
            "EnchantmentEntry",
            1,
            _struct_field("Asset", _named(asset_ref))
            + _struct_field("Quality", _primitive(8))
            + _struct_field("ExaltStacks", _primitive(5)),
            3,
        ),
        _typedef(trait, "Trait", 1, _struct_field("Asset", _named(asset_ref)), 1),
        _typedef(
            customization,
            "CharacterCustomization",
            2,
            _struct_field("Beard", _primitive(1))
            + _struct_field("HeadTypeIndex", _primitive(1))
            + _struct_field("Gender", _named(gender)),
            3,
        ),
        _typedef(gender, "HeroGender", 3, b"\x04", 0),
    ]:
        records.append(record)
        names.append(name)
    type_defs = b"".join(records)
    name_block = b"".join(names)
    return struct.pack("<IIII", 1, len(type_defs), len(records), len(name_block)) + type_defs + name_block + _named(root)


def _list_schema() -> bytes:
    root = bytes.fromhex("10000000000000000000000000000001")
    list_guid = bytes.fromhex("10000000000000000000000000000002")
    records = []
    names = []
    for record, name in [
        _typedef(root, "Root", 0, _field("Values", b"\x0b" + list_guid + _primitive(5)), 1),
        _typedef(list_guid, "System.Collections.Generic.List<T>", 0, b"\x00" + b"\x02", 1),
    ]:
        records.append(record)
        names.append(name)
    type_defs = b"".join(records)
    name_block = b"".join(names)
    return struct.pack("<IIII", 1, len(type_defs), len(records), len(name_block)) + type_defs + name_block + _named(root)


def _realm_inventory_schema(item_kind: int = 1) -> bytes:
    root = bytes.fromhex("20000000000000000000000000000001")
    inventory = bytes.fromhex("20000000000000000000000000000002")
    item = bytes.fromhex("20000000000000000000000000000003")
    asset_ref = bytes.fromhex("20000000000000000000000000000004")
    stack = bytes.fromhex("20000000000000000000000000000005")
    durability = bytes.fromhex("20000000000000000000000000000006")
    list_guid = bytes.fromhex("20000000000000000000000000000007")
    records = []
    names = []
    for record, name in [
        _typedef(root, "Quantum.RealmContents", 0, _field("RealmInventory", _named(inventory)), 1),
        _typedef(inventory, "Quantum.PersistentInventory", 1, _struct_field("Items", b"\x0b" + list_guid + _named(item)), 1),
        _typedef(
            item,
            "Quantum.PersistentItemInstance",
            item_kind,
            _struct_field("ItemData", _named(asset_ref))
            + _struct_field("Rarity", _primitive(5))
            + _struct_field("Level", _primitive(5))
            + _struct_field("Stack", _named(stack))
            + _struct_field("Durability", _named(durability)),
            5,
        ),
        _typedef(asset_ref, "AssetRef", item_kind, _struct_field("Id", _primitive(18)), 1),
        _typedef(stack, "Stack", item_kind, _struct_field("Count", _primitive(5)), 1),
        _typedef(durability, "Durability", item_kind, _struct_field("Durability", _primitive(5)), 1),
        _typedef(list_guid, "System.Collections.Generic.List<T>", 0, b"\x00" + b"\x02", 1),
    ]:
        records.append(record)
        names.append(name)
    type_defs = b"".join(records)
    name_block = b"".join(names)
    return struct.pack("<IIII", 1, len(type_defs), len(records), len(name_block)) + type_defs + name_block + _named(root)


def test_parse_cerimal_document_splits_uncompressed_sections():
    data = _doc(b"schema", b"\x02\x03\x05", b"content")

    document = parse_cerimal_documents(data)[0]

    assert document.version == 3
    assert document.schema == b"schema"
    assert document.backref_offsets == [3, 5]
    assert document.content == b"content"
    assert document.decompressed_content() == b"content"


def test_parse_cerimal_document_decodes_schema_root_type_name():
    guid = bytes.fromhex("00112233445566778899aabbccddeeff")
    data = _doc(_schema_with_root(guid, "Quantum.CharacterContents"), b"\x00", b"content")

    document = parse_cerimal_documents(data)[0]

    assert document.root_type == "Quantum.CharacterContents"


def test_parse_cerimal_documents_reads_concatenated_documents():
    first_guid = bytes.fromhex("00112233445566778899aabbccddeeff")
    second_guid = bytes.fromhex("ffeeddccbbaa99887766554433221100")
    data = (
        _doc(_schema_with_root(first_guid, "Quantum.CharacterMetadata"), b"\x00", b"one")
        + _doc(_schema_with_root(second_guid, "Quantum.CharacterContents"), b"\x00", b"two")
    )

    documents = parse_cerimal_documents(data)

    assert [document.root_type for document in documents] == [
        "Quantum.CharacterMetadata",
        "Quantum.CharacterContents",
    ]
    assert [document.content for document in documents] == [b"one", b"two"]


def test_parse_cerimal_document_decompresses_zstd_dictionary_content():
    dictionary = b"wicked-dictionary" * 512
    payload = b"CharacterContents Inventory PersistentInventoryItem"
    compression_dict = zstd.ZstdCompressionDict(dictionary)
    compressed = zstd.ZstdCompressor(dict_data=compression_dict).compress(payload)

    document = parse_cerimal_documents(_doc(b"schema", b"", compressed, compression=1))[0]

    assert document.decompressed_content(dictionary) == payload


def test_inventory_snapshots_from_cerimal_document_extracts_owned_item_fields():
    item_guid = 1379645004017653480
    enchantment_guid = 1559287613257208805
    trait_guid = 808
    content = (
        b"\x02"  # root class
        + b"\x08\x00\x00\x00"
        + struct.pack("<I", 1)
        + b"\x0a"  # Inventory array, one entry
        + item_guid.to_bytes(8, "little")
        + struct.pack("<ii", 12, 2)
        + struct.pack("<ii", 75, 1)
        + b"\x0a"  # Enchantment array, one entry
        + enchantment_guid.to_bytes(8, "little")
        + (9223325240971522048).to_bytes(8, "little")
        + struct.pack("<i", 4)
        + trait_guid.to_bytes(8, "little")
        + struct.pack("<i", 3)
    )
    document = parse_cerimal_documents(_doc(_inventory_schema(), b"\x00", content))[0]

    assert inventory_snapshots_from_cerimal_document(document) == [
        {
            "index": 0,
            "itemPath": "Inventory[0]",
            "assetGuid": str(item_guid),
            "level": 12,
            "rarityNum": 2,
            "durability": 75,
            "stackCount": 1,
            "slotNum": 3,
            "runeGuids": [],
            "enchantmentGuids": [str(enchantment_guid)],
            "enchantmentQualities": ["9223325240971522048"],
            "enchantmentExaltStacks": [4],
            "traitGuid": str(trait_guid),
        }
    ]


def test_cerimal_content_reader_decodes_class_list_members_with_type_arguments():
    document = parse_cerimal_documents(
        _doc(_list_schema(), b"\x00", b"\x02" + b"\x02" + b"\x02" + struct.pack("<ii", 7, 8))
    )[0]

    assert inventory_snapshots_from_cerimal_document(document) == []
    schema = __import__("app.wicked_app.cerimal", fromlist=["_parse_schema"])._parse_schema(document.schema)
    content = __import__("app.wicked_app.cerimal", fromlist=["_parse_content_root"])._parse_content_root(
        schema,
        document.content,
    )
    assert content["Values"]["$list0"] == [7, 8]


def test_inventory_snapshots_from_realm_inventory_items():
    item_guid = 469638929948347920
    content = (
        b"\x02"
        + b"\x02"
        + b"\x01"
        + item_guid.to_bytes(8, "little")
        + struct.pack("<ii", 3, 9)
        + struct.pack("<ii", 2, 88)
    )
    document = parse_cerimal_documents(_doc(_realm_inventory_schema(), b"\x00", content))[0]

    assert inventory_snapshots_from_cerimal_document(document) == [
        {
            "index": 0,
            "itemPath": "RealmInventory.Items[0]",
            "assetGuid": str(item_guid),
            "level": 9,
            "rarityNum": 3,
            "durability": 88,
            "stackCount": 2,
            "slotNum": -1,
            "runeGuids": [],
            "enchantmentGuids": [],
            "enchantmentQualities": [],
            "enchantmentExaltStacks": [],
            "traitGuid": "",
        }
    ]


def test_activity_inventory_snapshots_label_vendor_and_generated_rewards():
    activity_snapshots = __import__(
        "app.wicked_app.cerimal",
        fromlist=["_activity_inventory_snapshots"],
    )._activity_inventory_snapshots
    vendor_guid = 111
    reward_guid = 222

    snapshots = activity_snapshots(
        {
            "VendorInventoryRestockActivityPersistentStates": {
                "$list0": [
                    {
                        "ActivityGuid": {"Id": 333},
                        "Inventory": {
                            "Items": {
                                "$list0": [
                                    {
                                        "ItemData": {"Id": vendor_guid},
                                        "Rarity": 1,
                                        "Level": 9,
                                        "Stack": {"Count": 1},
                                        "Durability": {"Durability": 88},
                                    }
                                ]
                            }
                        }
                    }
                ]
            },
            "ActivityStates": {"$list0": [{"Activity": {"Id": 444}, "ActivityStatus": 2}]},
            "BountyActivityPersistentStates": {"$list0": [{"Activity": {"Id": 444}}]},
            "ActivityRewardDistributionPersistentStates": {
                "$list0": [
                    {
                        "Activity": {"Id": 444},
                        "GeneratedRandomRewardEntries": {
                            "$list0": [
                                {
                                    "Item": {
                                        "ItemData": {"Id": reward_guid},
                                        "Rarity": 2,
                                        "Level": 12,
                                        "Stack": {"Count": 1},
                                        "Durability": {"Durability": 100},
                                    },
                                    "Sources": [{"Id": 555}],
                                }
                            ]
                        }
                    }
                ]
            },
        }
    )

    assert snapshots[0]["itemPath"] == (
        "ActivitiesRealmSerializedData.VendorInventoryRestockActivityPersistentStates.$list0[0]"
        ".Inventory.Items.$list0[0]"
    )
    assert snapshots[0]["storageKind"] == "vendor_stock"
    assert snapshots[0]["activityGuid"] == "333"
    assert snapshots[1]["itemPath"] == (
        "ActivitiesRealmSerializedData.ActivityRewardDistributionPersistentStates.$list0[0]"
        ".GeneratedRandomRewardEntries.$list0[0].Item"
    )
    assert snapshots[1]["storageKind"] == "generated_activity_reward"
    assert snapshots[1]["storageLabel"] == "Bounty/challenge reward - not owned"
    assert snapshots[1]["activityGuid"] == "444"
    assert snapshots[1]["activityKind"] == "bounty"
    assert snapshots[1]["sourceGuids"] == ["555"]


def test_persistent_item_snapshots_scan_unreachable_item_instances_by_asset_guid():
    item_guid = 145050438693965008
    content = (
        b"\x02"
        + b"\x02"
        + b"\x00"
        + item_guid.to_bytes(8, "little")
        + struct.pack("<ii", 3, 11)
        + struct.pack("<ii", 4, 67)
    )
    document = parse_cerimal_documents(_doc(_realm_inventory_schema(), b"\x00", content))[0]

    assert persistent_item_snapshots_from_cerimal_document(document, {item_guid}) == [
        {
            "index": 3,
            "itemPath": "PersistentItemInstance@byte:3",
            "assetGuid": str(item_guid),
            "level": 11,
            "rarityNum": 3,
            "durability": 67,
            "stackCount": 4,
            "slotNum": -1,
            "runeGuids": [],
            "enchantmentGuids": [],
            "enchantmentQualities": [],
            "enchantmentExaltStacks": [],
            "traitGuid": "",
        }
    ]


def test_persistent_item_guid_hits_scans_content_once_for_all_asset_guids():
    from app.wicked_app import cerimal as cerimal_module

    guid_a = 145050438693965008
    guid_b = 145050438693965999
    content = b"\x00" + guid_a.to_bytes(8, "little") + b"\x01\x02" + guid_b.to_bytes(8, "little")

    assert cerimal_module._persistent_item_guid_hits(content, {guid_a, guid_b}) == [
        (1, guid_a),
        (11, guid_b),
    ]


def test_blittable_layout_reuses_schema_cache():
    from app.wicked_app import cerimal as cerimal_module

    document = parse_cerimal_documents(_doc(_realm_inventory_schema(item_kind=2), b"\x00", b"\x02\x00"))[0]
    schema = cerimal_module._parse_schema(document.schema)
    item_ref = cerimal_module._named_type_ref(schema, "Quantum.PersistentItemInstance")
    assert item_ref is not None

    counter = {"calls": 0}
    original = cerimal_module._primitive_size_align

    def counting_primitive_size_align(well_known_type):
        counter["calls"] += 1
        return original(well_known_type)

    cerimal_module._primitive_size_align = counting_primitive_size_align
    try:
        assert cerimal_module._blittable_layout(item_ref, schema, ()) == (24, 8)
        first_pass_calls = counter["calls"]
        assert first_pass_calls > 0

        assert cerimal_module._blittable_layout(item_ref, schema, ()) == (24, 8)
        second_pass_calls = counter["calls"] - first_pass_calls
    finally:
        cerimal_module._primitive_size_align = original

    assert second_pass_calls == 0


def test_persistent_item_snapshots_skip_malformed_guid_hits():
    item_guid = 145050438693965008
    content = b"\x02" + item_guid.to_bytes(8, "little") + (b"\xff" * 2048)
    document = parse_cerimal_documents(_doc(_realm_inventory_schema(), b"\x00", content))[0]

    assert persistent_item_snapshots_from_cerimal_document(document, {item_guid}) == []


def test_bytes_that_look_like_an_item_do_not_read_the_rest_of_the_save(monkeypatch):
    from app.wicked_app import cerimal as cerimal_module

    item_guid = 145050438693965008
    content = b"\x02" + item_guid.to_bytes(8, "little") + (b"\xff" * 100_000)
    document = parse_cerimal_documents(_doc(_realm_inventory_schema(), b"\x00", content))[0]
    sizes = []
    original = cerimal_module._parse_value

    def recording_parse_value(type_ref, schema, reader, *rest):
        sizes.append(len(reader.data))
        return original(type_ref, schema, reader, *rest)

    monkeypatch.setattr(cerimal_module, "_parse_value", recording_parse_value)

    assert persistent_item_snapshots_from_cerimal_document(document, {item_guid}) == []
    assert 0 < max(sizes) <= cerimal_module.LARGEST_ITEM_BYTES


def test_persistent_item_snapshots_skip_implausible_stack_hits():
    item_guid = 145050438693965008
    content = (
        b"\x02"
        + item_guid.to_bytes(8, "little")
        + struct.pack("<ii", 3, 11)
        + struct.pack("<ii", 4, 1288568832)
        + struct.pack("<ii", 4, 67)
    )
    document = parse_cerimal_documents(_doc(_realm_inventory_schema(), b"\x00", content))[0]

    assert persistent_item_snapshots_from_cerimal_document(document, {item_guid}) == []


def test_scanned_item_validation_rejects_implausible_creation_level():
    is_scanned = __import__("app.wicked_app.cerimal", fromlist=["_is_scanned_item_instance"])._is_scanned_item_instance

    assert not is_scanned(
        {
            "ItemData": {"Id": 145050438693965008},
            "Level": 1,
            "CreationLevel": -1,
            "Rarity": 2,
            "Stack": {"Count": 1},
            "Durability": {"Durability": 90},
        },
        145050438693965008,
    )


def _schema(definitions: list[tuple[bytes, str, int, bytes, int]], root: bytes) -> bytes:
    records, names = zip(*(_typedef(*definition) for definition in definitions))
    type_defs = b"".join(records)
    name_block = b"".join(names)
    return struct.pack("<IIII", 1, len(type_defs), len(records), len(name_block)) + type_defs + name_block + _named(root)


def _parse_whole_content(schema_bytes: bytes, content: bytes):
    schema = cerimal_module._parse_schema(schema_bytes)
    reader = cerimal_module._Reader(content)
    value = cerimal_module._parse_node(schema.root_type_ref, schema, reader, [], ())
    assert reader.offset == len(content)
    return value


def _guid(value: int) -> bytes:
    return value.to_bytes(16, "big")


@pytest.mark.parametrize(
    ("kind", "padding"),
    [(1, b""), (2, b"\x00\x00\x00")],
)
def test_only_blittable_structs_have_padding(kind, padding):
    root, pair = _guid(1), _guid(2)
    schema = _schema(
        [
            (root, "Root", 0, _field("Pair", _named(pair)) + _field("After", _primitive(5)), 2),
            (pair, "Pair", kind, _struct_field("Flag", _primitive(2)) + _struct_field("Number", _primitive(5)), 2),
        ],
        root,
    )

    content = _parse_whole_content(schema, b"\x02" + b"\x07" + padding + struct.pack("<ii", 8, 9))

    assert content == {"Pair": {"Flag": 7, "Number": 8}, "After": 9}


def test_class_map_member_is_read_as_key_value_pairs():
    root, dictionary = _guid(1), _guid(2)
    schema = _schema(
        [
            (root, "Root", 0, _field("Values", _named(dictionary)) + _field("After", _primitive(5)), 2),
            (dictionary, "Dictionary", 0, b"\x01" + _primitive(2) + _primitive(5), 1),
        ],
        root,
    )

    content = _parse_whole_content(
        schema,
        b"\x02" + b"\x02" + b"\x02" + struct.pack("<BiBi", 1, 10, 2, 20) + struct.pack("<i", 9),
    )

    assert content == {"Values": {"$map0": [(1, 10), (2, 20)]}, "After": 9}


@pytest.mark.parametrize("nested_in_pair", [False, True])
def test_nested_generic_arguments_resolve_against_the_parent(nested_in_pair):
    root, wrapper, list_guid, pair = _guid(1), _guid(2), _guid(3), _guid(4)
    first_argument, second_argument = b"\x02", b"\x0a"
    element = b"\x0b" + pair + second_argument if nested_in_pair else second_argument
    schema = _schema(
        [
            (root, "Root", 0, _field("Wrapper", b"\x13" + wrapper + _primitive(2) + _primitive(5)), 1),
            (wrapper, "Wrapper", 1, _struct_field("Items", b"\x0b" + list_guid + element), 1),
            (list_guid, "List", 0, b"\x00" + first_argument, 1),
            (pair, "Box", 1, _struct_field("Value", first_argument), 1),
        ],
        root,
    )

    content = _parse_whole_content(schema, b"\x02" + b"\x02" + b"\x02" + struct.pack("<ii", 300, 400))

    values = [{"Value": 300}, {"Value": 400}] if nested_in_pair else [300, 400]
    assert content == {"Wrapper": {"Items": {"$list0": values}}}


def test_realm_storage_items_keep_their_storage_id():
    root, storage, inventory, item, asset_ref, list_guid = (_guid(value) for value in range(1, 7))
    schema = _schema(
        [
            (root, "Quantum.RealmContents", 0, _field("PersistentInventories", b"\x0b" + list_guid + _named(storage)), 1),
            (storage, "Storage", 1, _struct_field("Id", _named(asset_ref)) + _struct_field("Inventory", _named(inventory)), 2),
            (inventory, "Inventory", 1, _struct_field("Items", b"\x0b" + list_guid + _named(item)), 1),
            (item, "Item", 1, _struct_field("ItemData", _named(asset_ref)) + _struct_field("Level", _primitive(5)), 2),
            (asset_ref, "Reference", 1, _struct_field("Id", _primitive(18)) + _struct_field("Value", _primitive(5)), 2),
            (list_guid, "List", 0, b"\x00\x02", 1),
        ],
        root,
    )
    content = (
        b"\x02" + b"\x02" + b"\x01"
        + struct.pack("<Qi", 0, 36)
        + b"\x02" + b"\x01"
        + struct.pack("<Qi", 123, 0)
        + struct.pack("<i", 12)
    )

    [snapshot] = inventory_snapshots_from_cerimal_document(parse_cerimal_documents(_doc(schema, b"\x00", content))[0])

    assert snapshot["itemPath"] == "PersistentInventories[36].Inventory.Items[0]"
    assert snapshot["assetGuid"] == "123"
    assert snapshot["level"] == 12


def test_enchantment_without_stored_quality_is_unknown_not_zero():
    entries = cerimal_module._enchantment_entries(
        [{"Asset": {"Id": 5}, "Level": 3, "ExaltStacks": 0}, {"Asset": {"Id": 6}, "Quality": 0, "ExaltStacks": 1}]
    )

    assert entries == [("5", None, 0, 3), ("6", "0", 1, None)]


def test_realm_progress_has_activities_and_world_events(monkeypatch):
    realm = {
        "ActivitiesRealmSerializedData": {"ActivityStates": [{"Activity": {"Id": 7}, "ActivityStatus": 2}]},
        "PrimeStates": {"Values": [{"Id": {"Value": 900}, "Value": 5}, {"Id": {"Value": 901}, "Value": 0}]},
    }
    monkeypatch.setattr(cerimal_module, "_parse_schema", lambda schema: None)
    monkeypatch.setattr(cerimal_module, "_document_content_payload", lambda document, dictionary: b"")
    monkeypatch.setattr(cerimal_module, "_parse_content_root", lambda schema, content: realm)

    assert cerimal_module.realm_progress_from_cerimal_document(
        SimpleNamespace(root_type="Quantum.RealmContents", schema=b"")
    ) == ({7: 2}, {900: 5, 901: 0})
    assert cerimal_module.realm_progress_from_cerimal_document(SimpleNamespace(root_type="Quantum.CharacterContents")) == ({}, {})
