from __future__ import annotations

import struct
import re
import uuid
from dataclasses import dataclass, field, replace
from io import BytesIO
from typing import Any

from .merchants import VENDOR_BUYBACK, VENDOR_STOCK, VENDOR_TRADE


MAGIC = b"CERIMAL"
HEADER_SIZE = 28
COMPRESSION_NONE = 0
COMPRESSION_ZSTD_SAVE_DATA = 1
LARGEST_ITEM_BYTES = 16_384  # the largest item in 16 saves was 200 bytes
ACTIVE_STATUS = 2
ACTIVITY_KINDS = {"bounty": "BountyActivityPersistentStates", "challenge": "ChallengeActivityPersistentStates"}


@dataclass(frozen=True)
class _TypeRef:
    kind: str
    value: int | bytes | None = None
    element: "_TypeRef | None" = None
    type_args: tuple["_TypeRef", ...] = ()


@dataclass(frozen=True)
class _TypeDef:
    kind: int
    guid: bytes
    name: str
    members: tuple[tuple[str, _TypeRef], ...]
    base_ref: _TypeRef | None = None
    enum_underlying: str = "i32"


@dataclass(frozen=True)
class _Schema:
    type_defs: dict[bytes, _TypeDef]
    root_type_ref: _TypeRef
    blittable_fields_cache: dict[
        tuple[bytes, tuple[_TypeRef, ...]],
        tuple[int, int, tuple[tuple[str, int, int, _TypeRef], ...]] | None,
    ] = field(default_factory=dict, compare=False, repr=False)
    blittable_layout_cache: dict[
        tuple[_TypeRef, tuple[_TypeRef, ...]],
        tuple[int, int] | None,
    ] = field(default_factory=dict, compare=False, repr=False)


_CACHE_MISS = object()


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def bytes(self, length: int) -> bytes:
        end = self.offset + length
        if end > len(self.data):
            raise ValueError("Truncated CERIMAL content")
        value = self.data[self.offset:end]
        self.offset = end
        return value

    def u8(self) -> int:
        return self.bytes(1)[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.bytes(4))[0]

    def u7(self) -> int:
        value, self.offset = _read_7bit_int(self.data, self.offset)
        return value

    def name(self) -> str:
        return self.bytes(self.u8()).decode("utf-8")

    def name7(self) -> str:
        return self.bytes(self.u7()).decode("utf-8")


@dataclass(frozen=True)
class CerimalDocument:
    version: int
    schema_size: int
    content_size: int
    compression_type: int
    checksum: int
    byte_length: int
    root_type: str | None
    schema: bytes
    backref_offsets: list[int]
    content: bytes

    @property
    def dictionary_id(self) -> int:
        if self.compression_type != COMPRESSION_ZSTD_SAVE_DATA:
            return 0

        import zstandard as zstd

        try:
            return zstd.get_frame_parameters(self.content).dict_id
        except zstd.ZstdError as exc:
            raise ValueError(f"Invalid CERIMAL zstd content: {exc}") from exc

    def decompressed_content(self, dictionary: bytes | None = None) -> bytes:
        if self.compression_type == COMPRESSION_NONE:
            return self.content
        if self.compression_type != COMPRESSION_ZSTD_SAVE_DATA:
            raise ValueError(f"Unsupported CERIMAL compression type: {self.compression_type}")
        if not dictionary:
            raise ValueError("CERIMAL zstd content requires a dictionary")

        import zstandard as zstd

        zstd_dict = zstd.ZstdCompressionDict(dictionary)
        try:
            reader = zstd.ZstdDecompressor(dict_data=zstd_dict).stream_reader(BytesIO(self.content))
            return reader.read()
        except zstd.ZstdError as exc:
            raise ValueError(f"CERIMAL zstd content does not match the dictionary: {exc}") from exc


def parse_cerimal_documents(data: bytes) -> list[CerimalDocument]:
    documents: list[CerimalDocument] = []
    offset = 0
    while offset < len(data):
        document = _parse_cerimal_document_at(data, offset)
        documents.append(document)
        offset += document.byte_length
    return documents


def inventory_snapshots_from_cerimal_document(
    document: CerimalDocument,
    dictionary: bytes | None = None,
) -> list[dict[str, Any]]:
    if document.root_type not in {"Quantum.CharacterContents", "Quantum.RealmContents"}:
        return []

    schema = _parse_schema(document.schema)
    content = _document_content_payload(document, dictionary)

    if document.root_type == "Quantum.RealmContents":
        realm = _parse_content_root(schema, content)
        return [
            _snapshot_from_item_instance(item, index, f"RealmInventory.Items[{index}]", -1)
            for index, item in enumerate(_as_list(_find(realm, "RealmInventory.Items")))
        ] + _storage_snapshots(realm) + _buyback_snapshots(realm) + _activity_inventory_snapshots(
            _find(realm, "ActivitiesRealmSerializedData")
        )

    inventory = _parse_root_field(schema, content, "Inventory")
    entries = _as_list(inventory)
    if not entries:
        return []

    snapshots: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        slot = _node_int(_find(entry, "Slot"))
        snapshots.append(_snapshot_from_item_instance(_find(entry, "Item"), index, f"Inventory[{index}]", slot))
    return snapshots


def realm_progress_from_cerimal_document(
    document: CerimalDocument,
    dictionary: bytes | None = None,
) -> tuple[dict[int, int], dict[int, int]]:
    """The status of every activity, and the states of every world event."""
    if document.root_type != "Quantum.RealmContents":
        return {}, {}
    realm = _parse_content_root(_parse_schema(document.schema), _document_content_payload(document, dictionary))
    activity_statuses = {
        guid: _node_int(_find(state, "ActivityStatus")) or 0
        for state in _as_list(_find(realm, "ActivitiesRealmSerializedData.ActivityStates"))
        if (guid := _node_int(_find(state, "Activity.Id")))
    }
    world_events = {
        guid: _node_int(_find(event, "Value")) or 0
        for event in _as_list(_find(realm, "PrimeStates.Values"))
        if (guid := _node_int(_find(event, "Id.Value")))
    }
    return activity_statuses, world_events


def class_progress_from_cerimal_document(
    document: CerimalDocument,
    dictionary: bytes | None = None,
) -> list[dict[str, Any]]:
    if document.root_type != "Quantum.CharacterContents":
        return []
    content = _document_content_payload(document, dictionary)
    class_data = _parse_root_field(_parse_schema(document.schema), content, "ClassData")
    return [
        {
            "number": _node_int(_find(entry, "Class")) or 0,
            "points": _node_int(_find(entry, "CurrentPoints")) or 0,
            "earned": _node_int(_find(entry, "TotalPoints")) or 0,
            "unlocked": [
                *_guid_list(_find(entry, "UnlockedTraits"), "Id"),
                *_guid_list(_find(entry, "UnlockedRunes"), "Id"),
            ],
        }
        for entry in _as_list(_find(class_data, "Classes"))
    ]


def persistent_item_snapshots_from_cerimal_document(
    document: CerimalDocument,
    asset_guids: set[int],
    dictionary: bytes | None = None,
) -> list[dict[str, Any]]:
    if not asset_guids:
        return []
    schema = _parse_schema(document.schema)
    item_ref = _named_type_ref(schema, "Quantum.PersistentItemInstance")
    if item_ref is None:
        return []
    content = _document_content_payload(document, dictionary)
    snapshots: list[dict[str, Any]] = []
    seen_offsets: set[int] = set()
    for offset, guid in _persistent_item_guid_hits(content, asset_guids):
        if offset in seen_offsets:
            continue
        seen_offsets.add(offset)
        try:
            # Bytes that only look like an item can ask for the whole rest of the save.
            item = _parse_value(item_ref, schema, _Reader(content[offset : offset + LARGEST_ITEM_BYTES]), 0, [], ())
        except (RecursionError, ValueError, KeyError, struct.error):
            item = None
        if _is_scanned_item_instance(item, guid):
            snapshots.append(_snapshot_from_item_instance(item, offset, f"PersistentItemInstance@byte:{offset}", -1))
    return sorted(snapshots, key=lambda snapshot: int(snapshot["index"]))


def _persistent_item_guid_hits(content: bytes, asset_guids: set[int]) -> list[tuple[int, int]]:
    if not asset_guids or len(content) < 8:
        return []
    hits: list[tuple[int, int]] = []
    for offset in range(0, len(content) - 7):
        guid = int.from_bytes(content[offset : offset + 8], "little", signed=False)
        if guid in asset_guids:
            hits.append((offset, guid))
    return hits


def _is_scanned_item_instance(item: Any, asset_guid: int) -> bool:
    level = _node_int(_find(item, "Level"))
    creation_level = _node_int(_find(item, "CreationLevel"))
    rarity = _node_int(_find(item, "Rarity"))
    stack_count = _node_int(_find(item, "Stack.Count"))
    durability = _node_int(_find(item, "Durability.Durability"))
    return (
        _node_int(_find(item, "ItemData.Id")) == asset_guid
        and level is not None
        and 0 <= level <= 999
        and (creation_level is None or 0 <= creation_level <= 999)
        and rarity is not None
        and 0 <= rarity <= 10
        and (stack_count is None or 0 <= stack_count <= 9999)
        and (durability is None or 0 <= durability <= 100)
    )


def _parse_cerimal_document_at(data: bytes, base_offset: int) -> CerimalDocument:
    if len(data) - base_offset < HEADER_SIZE:
        raise ValueError("CERIMAL data is shorter than the header")
    if data[base_offset : base_offset + len(MAGIC)] != MAGIC:
        raise ValueError("Invalid CERIMAL magic")

    version = data[base_offset + 7]
    schema_size, content_size, compression_type, checksum = struct.unpack_from("<IIIQ", data, base_offset + 8)
    schema_start = base_offset + HEADER_SIZE
    schema_end = schema_start + schema_size
    if schema_end > len(data):
        raise ValueError("CERIMAL schema extends past end of file")

    body_end = schema_end + content_size
    if body_end > len(data):
        raise ValueError("CERIMAL content extends past end of file")
    if compression_type == COMPRESSION_ZSTD_SAVE_DATA:
        backref_offsets = []
        content_start = schema_end
    else:
        backref_offsets, content_start = _read_backref_table(data, schema_end)
        if content_start > body_end:
            raise ValueError("CERIMAL backref table extends past content block")

    root_type = _parse_schema_root_type(data[schema_start:schema_end])
    return CerimalDocument(
        version=version,
        schema_size=schema_size,
        content_size=content_size,
        compression_type=compression_type,
        checksum=checksum,
        byte_length=body_end - base_offset,
        root_type=root_type,
        schema=data[schema_start:schema_end],
        backref_offsets=backref_offsets,
        content=data[content_start:body_end],
    )


def _parse_schema_root_type(schema: bytes) -> str | None:
    if len(schema) < 16:
        return None
    _, type_defs_total_bytes, type_def_count, name_strings_total_bytes = struct.unpack_from("<IIII", schema, 0)
    type_defs_start = 16
    names_start = type_defs_start + type_defs_total_bytes
    root_ref_start = names_start + name_strings_total_bytes
    if names_start > len(schema) or root_ref_start >= len(schema):
        return None

    guids: list[bytes] = []
    offset = type_defs_start
    for _ in range(type_def_count):
        if offset + 28 > len(schema):
            return None
        variable_size = struct.unpack_from("<I", schema, offset)[0]
        record_size = 28 + variable_size
        if offset + record_size > len(schema):
            return None
        guids.append(schema[offset + 12 : offset + 28])
        offset += record_size

    names: dict[bytes, str] = {}
    offset = names_start
    for guid in guids:
        name, offset = _read_7bit_string(schema, offset)
        names[guid] = name

    root_guid, _ = _read_type_ref_guid(schema, root_ref_start)
    return names.get(root_guid) if root_guid else None


def _parse_schema(schema: bytes) -> _Schema:
    reader = _Reader(schema)
    reader.u32()
    reader.u32()
    type_def_count = reader.u32()
    reader.u32()

    pending: list[dict[str, Any]] = []
    for _ in range(type_def_count):
        start = reader.offset
        variable_size = reader.u32()
        end = start + 28 + variable_size
        flags = reader.u32()
        kind = flags & 0x03
        has_base = bool(flags & 0x04)
        member_count = (flags >> 8) & 0x00FF_FFFF
        reader.u32()
        guid = reader.bytes(16)
        base_ref = _read_base_type_ref(reader) if has_base else None
        members: list[tuple[str, _TypeRef]] = []
        enum_underlying = "i32"

        if kind == 0:
            for index in range(member_count):
                member_kind = reader.u8()
                if member_kind == 0:
                    members.append((f"$list{index}", _TypeRef("list", element=_read_type_ref(reader))))
                elif member_kind == 1:
                    key_ref = _read_type_ref(reader)
                    value_ref = _read_type_ref(reader)
                    members.append((f"$map{index}", _TypeRef("map", type_args=(key_ref, value_ref))))
                elif member_kind == 2:
                    members.append((reader.name(), _read_type_ref(reader)))
                else:
                    raise ValueError(f"Unknown CERIMAL class member kind: {member_kind}")
        elif kind in (1, 2):
            for _ in range(member_count):
                members.append((reader.name(), _read_type_ref(reader)))
        elif kind == 3:
            enum_underlying = ("u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64")[reader.u8() & 0x07]
            for _ in range(member_count):
                reader.name()
                _read_enum_value(reader, enum_underlying)
        else:
            raise ValueError(f"Unknown CERIMAL type definition kind: {kind}")

        reader.offset = end
        pending.append(
            {
                "kind": kind,
                "guid": guid,
                "members": tuple(members),
                "base_ref": base_ref,
                "enum_underlying": enum_underlying,
            }
        )

    names = [reader.name7() for _ in pending]
    root_type_ref = _read_type_ref(reader)
    type_defs = {
        item["guid"]: _TypeDef(
            kind=item["kind"],
            guid=item["guid"],
            name=names[index],
            members=item["members"],
            base_ref=item["base_ref"],
            enum_underlying=item["enum_underlying"],
        )
        for index, item in enumerate(pending)
    }
    return _Schema(type_defs=type_defs, root_type_ref=root_type_ref)


def _parse_content_root(schema: _Schema, content: bytes) -> Any:
    return _parse_node(schema.root_type_ref, schema, _Reader(content), [], ())


def _named_type_ref(schema: _Schema, type_name: str) -> _TypeRef | None:
    for guid, type_def in schema.type_defs.items():
        if type_def.name == type_name:
            return _TypeRef("named", guid)
    return None


def _document_content_payload(document: CerimalDocument, dictionary: bytes | None) -> bytes:
    content = document.decompressed_content(dictionary)
    if document.compression_type == COMPRESSION_ZSTD_SAVE_DATA:
        _, content_start = _read_backref_table(content, 0)
        return content[content_start:]
    return content


def _parse_root_field(schema: _Schema, content: bytes, field_name: str) -> Any:
    reader = _Reader(content)
    backrefs: list[Any] = []
    root_ref = schema.root_type_ref
    if _needs_tag(root_ref, schema):
        tag = reader.u7()
        if tag & 0x03 == 0:
            return None
        if tag & 0x03 == 3:
            root_ref = _read_type_ref(reader)
        elif tag & 0x03 != 2:
            raise ValueError("CERIMAL root field parser only supports concrete roots")
    if root_ref.kind != "named" or not isinstance(root_ref.value, bytes):
        return None
    root_def = schema.type_defs[root_ref.value]
    type_args = root_ref.type_args
    if root_def.base_ref is not None:
        _parse_value(root_def.base_ref, schema, reader, 0, backrefs, type_args)
    for name, member_ref in root_def.members:
        value = _parse_node(member_ref, schema, reader, backrefs, type_args)
        if name == field_name:
            return value
    return None


def _snapshot_from_item_instance(item: Any, index: int, item_path: str, slot: int | None) -> dict[str, Any]:
    enchantments = _enchantment_entries(_find(item, "Enchantment.value.Enchantment"))
    snapshot = {
        "index": index,
        "itemPath": item_path,
        "assetGuid": _node_guid(_find(item, "ItemData.Id")),
        "level": _node_int(_find(item, "Level")) or 0,
        "rarityNum": _node_int(_find(item, "Rarity")) or 0,
        "durability": _node_int(_find(item, "Durability.Durability")) or 0,
        "stackCount": _node_int(_find(item, "Stack.Count")) or 1,
        "slotNum": -1 if slot in (None, 4294967295) else slot,
        "runeGuids": _guid_list(_find(item, "Weapon.value.RuneSlots"), "RuneDataId.Id"),
        "enchantmentGuids": [guid for guid, _, _, _ in enchantments],
        "enchantmentQualities": [quality for _, quality, _, _ in enchantments],
        "enchantmentExaltStacks": [exalt for _, _, exalt, _ in enchantments],
        "traitGuid": _blank_zero_guid(_node_guid(_find(item, "Enchantment.value.Trait.Asset.Id"))),
    }
    if gem_guids := _gem_guids(_find(item, "Enchantment.value.Gems")):
        snapshot["gemGuids"] = gem_guids
    if (potential := _node_int(_find(item, "Enchantment.value.Potential.value.StoredPoints"))) is not None:
        snapshot["potential"] = potential
    if (gem_slots := _node_int(_find(item, "Enchantment.value.Potential.value.GemSlotCount"))) is not None:
        snapshot["gemSlots"] = gem_slots + (_node_int(_find(item, "Enchantment.value.ExtraGemSlots")) or 0)
    if rerolls := _node_int(_find(item, "Enchantment.value.ReRollCount")):
        snapshot["reRollCount"] = rerolls
    levels = [level for _, _, _, level in enchantments]
    if any(level is not None for level in levels):
        snapshot["enchantmentLevels"] = levels
    if (creation_level := _node_int(_find(item, "CreationLevel"))) is not None:
        snapshot["creationLevel"] = creation_level
    if (seed := _node_int(_find(item, "Seed"))) is not None:
        snapshot["seed"] = seed
    return snapshot


def _storage_snapshots(realm: Any) -> list[dict[str, Any]]:
    return [
        _snapshot_from_item_instance(
            item,
            index,
            f"PersistentInventories[{_find(storage, 'Id.Value')}].Inventory.Items[{index}]",
            -1,
        )
        for storage in _as_list(_find(realm, "PersistentInventories"))
        for index, item in enumerate(_as_list(_find(storage, "Inventory.Items")))
    ]


def _buyback_snapshots(realm: Any) -> list[dict[str, Any]]:
    return [
        {
            **_snapshot_from_item_instance(
                item, index, f"PlayerBuybacks[{player_index}].Inventory.Items[{index}]", -1
            ),
            "storageKind": VENDOR_BUYBACK,
        }
        for player_index, buybacks in enumerate(_as_list(_find(realm, "PlayerBuybacks")))
        for index, item in enumerate(_as_list(_find(buybacks, "Inventory.Items")))
    ]


def _trade_offer_snapshots(activities: Any) -> list[dict[str, Any]]:
    return [
        {
            **_snapshot_from_item_instance(
                _find(offer, "Reward"),
                index,
                f"ActivitiesRealmSerializedData.TradeOfferStockPersistentStates[{state_index}].Offers[{index}].Reward",
                -1,
            ),
            "storageKind": VENDOR_TRADE,
            "activityGuid": _node_guid(_find(state, "Activity.Id")),
            "tradeOfferGuid": _node_guid(_find(offer, "Offer.Id")),
        }
        for state_index, state in enumerate(_as_list(_find(activities, "TradeOfferStockPersistentStates")))
        for index, offer in enumerate(_as_list(_find(state, "Offers")))
        if _node_int(_find(offer, "RemainingStock"))
    ]


def _activity_inventory_snapshots(activities: Any) -> list[dict[str, Any]]:
    snapshots: list[dict[str, Any]] = []
    vendor_states = _as_list(_find(activities, "VendorInventoryRestockActivityPersistentStates"))
    for state_index, state in enumerate(vendor_states):
        for item_index, item in enumerate(_as_list(_find(state, "Inventory.Items"))):
            snapshot = _snapshot_from_item_instance(
                item,
                len(snapshots),
                (
                    "ActivitiesRealmSerializedData.VendorInventoryRestockActivityPersistentStates"
                    f".$list0[{state_index}].Inventory.Items.$list0[{item_index}]"
                ),
                -1,
            )
            snapshot["storageKind"] = VENDOR_STOCK
            if activity_guid := _node_guid(_find(state, "ActivityGuid.Id")):
                snapshot["activityGuid"] = activity_guid
            snapshots.append(snapshot)

    active_kinds = _active_bounties_and_challenges(activities)
    reward_states = _as_list(_find(activities, "ActivityRewardDistributionPersistentStates"))
    for state_index, state in enumerate(reward_states):
        activity_guid = _node_guid(_find(state, "Activity.Id"))
        if activity_guid not in active_kinds:
            continue
        for item_index, entry in enumerate(_as_list(_find(state, "GeneratedRandomRewardEntries"))):
            snapshot = _snapshot_from_item_instance(
                _find(entry, "Item"),
                len(snapshots),
                (
                    "ActivitiesRealmSerializedData.ActivityRewardDistributionPersistentStates"
                    f".$list0[{state_index}].GeneratedRandomRewardEntries.$list0[{item_index}].Item"
                ),
                -1,
            )
            snapshot["storageKind"] = "generated_activity_reward"
            snapshot["storageLabel"] = "Bounty/challenge reward - not owned"
            snapshot["activityGuid"] = activity_guid
            snapshot["activityKind"] = active_kinds[activity_guid]
            source_guids = _guid_list(entry.get("Sources") if isinstance(entry, dict) else None, "Id")
            if source_guids:
                snapshot["sourceGuids"] = source_guids
            snapshots.append(snapshot)
    return snapshots + _trade_offer_snapshots(activities)


def _active_bounties_and_challenges(activities: Any) -> dict[str, str]:
    """The save has rewards for every bounty and challenge, but the player can do only the active ones."""
    active = {
        _node_guid(_find(state, "Activity.Id"))
        for state in _as_list(_find(activities, "ActivityStates"))
        if _node_int(_find(state, "ActivityStatus")) == ACTIVE_STATUS
    }
    return {
        guid: kind
        for kind, states in ACTIVITY_KINDS.items()
        for state in _as_list(_find(activities, states))
        if (guid := _node_guid(_find(state, "Activity.Id"))) in active
    }


def _parse_node(
    type_ref: _TypeRef,
    schema: _Schema,
    reader: "_Reader",
    backrefs: list[Any],
    type_args: tuple[_TypeRef, ...],
) -> Any:
    resolved = _resolve_type_ref(type_ref, type_args)
    if not _needs_tag(resolved, schema):
        return _parse_value(resolved, schema, reader, 0, backrefs, type_args)

    tag = reader.u7()
    tag_kind = tag & 0x03
    if tag_kind == 0:
        return None
    if tag_kind == 1:
        index = tag >> 2
        return backrefs[index] if index < len(backrefs) else None
    if tag_kind == 2:
        value = _parse_value(resolved, schema, reader, tag >> 3, backrefs, type_args)
        if (tag >> 2) & 1:
            backrefs.append(value)
        return value
    if tag_kind == 3:
        return _parse_node(_read_type_ref(reader), schema, reader, backrefs, type_args)
    raise ValueError(f"Unknown CERIMAL node tag: {tag_kind}")


def _parse_value(
    type_ref: _TypeRef,
    schema: _Schema,
    reader: "_Reader",
    payload: int,
    backrefs: list[Any],
    type_args: tuple[_TypeRef, ...],
) -> Any:
    type_ref = _resolve_type_ref(type_ref, type_args)
    if type_ref.kind == "primitive":
        return _read_primitive(reader, int(type_ref.value), payload)
    if type_ref.kind == "array":
        length = payload
        return [_parse_node(type_ref.element, schema, reader, backrefs, type_args) for _ in range(length) if type_ref.element]
    if type_ref.kind == "list":
        length = reader.u7()
        return [_parse_node(type_ref.element, schema, reader, backrefs, type_args) for _ in range(length) if type_ref.element]
    if type_ref.kind == "map":
        length = reader.u7()
        key_ref, value_ref = type_ref.type_args
        return [
            (
                _parse_node(key_ref, schema, reader, backrefs, type_args),
                _parse_node(value_ref, schema, reader, backrefs, type_args),
            )
            for _ in range(length)
        ]
    if type_ref.kind != "named" or not isinstance(type_ref.value, bytes):
        raise ValueError(f"Unsupported CERIMAL TypeRef: {type_ref}")

    type_def = schema.type_defs[type_ref.value]
    if type_def.kind == 3:
        return _read_enum_value(reader, type_def.enum_underlying)
    effective_args = _effective_type_args(type_ref, type_args)
    if type_def.kind == 2 and (layout := _blittable_fields(type_def, schema, effective_args)) is not None:
        return _read_blittable_fields(reader, layout, schema, backrefs, effective_args)

    fields: dict[str, Any] = {}
    if type_def.kind == 0 and type_def.base_ref is not None:
        base_value = _parse_value(type_def.base_ref, schema, reader, 0, backrefs, effective_args)
        if isinstance(base_value, dict):
            fields.update(base_value)
    for name, member_ref in type_def.members:
        fields[name] = _parse_node(member_ref, schema, reader, backrefs, effective_args)
    return fields


def _read_blittable_fields(
    reader: "_Reader",
    layout: tuple[int, int, tuple[tuple[str, int, int, _TypeRef], ...]],
    schema: _Schema,
    backrefs: list[Any],
    type_args: tuple[_TypeRef, ...],
) -> dict[str, Any]:
    size, _, fields_layout = layout
    blob = reader.bytes(size)
    fields: dict[str, Any] = {}
    for name, offset, field_size, field_ref in fields_layout:
        fields[name] = _parse_value(field_ref, schema, _Reader(blob[offset : offset + field_size]), 0, backrefs, type_args)
    return fields


def _blittable_fields(
    type_def: _TypeDef,
    schema: _Schema,
    type_args: tuple[_TypeRef, ...],
) -> tuple[int, int, tuple[tuple[str, int, int, _TypeRef], ...]] | None:
    cache_key = (type_def.guid, type_args)
    cached = schema.blittable_fields_cache.get(cache_key, _CACHE_MISS)
    if cached is not _CACHE_MISS:
        return cached
    offset = 0
    max_align = 1
    fields: list[tuple[str, int, int, _TypeRef]] = []
    for name, field_ref in type_def.members:
        layout = _blittable_layout(_resolve_type_ref(field_ref, type_args), schema, type_args)
        if layout is None:
            schema.blittable_fields_cache[cache_key] = None
            return None
        field_size, field_align = layout
        offset = _align_up(offset, field_align)
        fields.append((name, offset, field_size, field_ref))
        offset += field_size
        max_align = max(max_align, field_align)
    layout = (_align_up(offset, max_align), max_align, tuple(fields))
    schema.blittable_fields_cache[cache_key] = layout
    return layout


def _blittable_layout(
    type_ref: _TypeRef,
    schema: _Schema,
    type_args: tuple[_TypeRef, ...],
) -> tuple[int, int] | None:
    type_ref = _resolve_type_ref(type_ref, type_args)
    cache_key = (type_ref, type_args)
    cached = schema.blittable_layout_cache.get(cache_key, _CACHE_MISS)
    if cached is not _CACHE_MISS:
        return cached
    if type_ref.kind == "primitive":
        layout = _primitive_size_align(int(type_ref.value))
        schema.blittable_layout_cache[cache_key] = layout
        return layout
    if type_ref.kind != "named" or not isinstance(type_ref.value, bytes):
        schema.blittable_layout_cache[cache_key] = None
        return None
    type_def = schema.type_defs.get(type_ref.value)
    if type_def is None:
        schema.blittable_layout_cache[cache_key] = None
        return None
    if type_def.kind == 3:
        size = _enum_size(type_def.enum_underlying)
        layout = (size, size)
        schema.blittable_layout_cache[cache_key] = layout
        return layout
    if type_def.kind != 2:
        schema.blittable_layout_cache[cache_key] = None
        return None
    fields = _blittable_fields(type_def, schema, _effective_type_args(type_ref, type_args))
    if fields is None:
        schema.blittable_layout_cache[cache_key] = None
        return None
    size, align, _ = fields
    layout = (size, align)
    schema.blittable_layout_cache[cache_key] = layout
    return layout


def _primitive_size_align(well_known_type: int) -> tuple[int, int] | None:
    return {
        0: (1, 1),
        1: (1, 1),
        2: (1, 1),
        3: (2, 2),
        4: (2, 2),
        5: (4, 4),
        6: (4, 4),
        7: (8, 8),
        8: (8, 8),
        9: (8, 8),
        10: (8, 8),
        11: (2, 2),
        12: (8, 8),
        13: (4, 4),
        14: (16, 4),
        15: (16, 4),
        17: (8, 8),
        18: (8, 8),
        19: (4, 4),
    }.get(well_known_type)


def _enum_size(underlying: str) -> int:
    return {"u8": 1, "i8": 1, "u16": 2, "i16": 2, "u32": 4, "i32": 4, "u64": 8, "i64": 8}[underlying]


def _align_up(offset: int, align: int) -> int:
    return (offset + align - 1) & ~(align - 1)


def _resolve_type_ref(type_ref: _TypeRef, type_args: tuple[_TypeRef, ...]) -> _TypeRef:
    if type_ref.kind == "type_arg" and isinstance(type_ref.value, int) and type_ref.value < len(type_args):
        return type_args[type_ref.value]
    return type_ref


def _effective_type_args(type_ref: _TypeRef, type_args: tuple[_TypeRef, ...]) -> tuple[_TypeRef, ...]:
    return tuple(_substitute_type_args(argument, type_args) for argument in type_ref.type_args) or type_args


def _substitute_type_args(type_ref: _TypeRef, type_args: tuple[_TypeRef, ...]) -> _TypeRef:
    if type_ref.kind == "type_arg":
        return _resolve_type_ref(type_ref, type_args)
    return replace(
        type_ref,
        element=_substitute_type_args(type_ref.element, type_args) if type_ref.element else None,
        type_args=tuple(_substitute_type_args(argument, type_args) for argument in type_ref.type_args),
    )


def _read_primitive(reader: "_Reader", well_known_type: int, payload: int) -> Any:
    if well_known_type == 0:
        return bool(reader.u8())
    if well_known_type == 1:
        return struct.unpack("<b", reader.bytes(1))[0]
    if well_known_type == 2:
        return reader.u8()
    if well_known_type == 3:
        return struct.unpack("<h", reader.bytes(2))[0]
    if well_known_type in (4, 11):
        return struct.unpack("<H", reader.bytes(2))[0]
    if well_known_type == 5:
        return struct.unpack("<i", reader.bytes(4))[0]
    if well_known_type == 6:
        return struct.unpack("<I", reader.bytes(4))[0]
    if well_known_type in (7, 9):
        return struct.unpack("<q", reader.bytes(8))[0]
    if well_known_type in (8, 10, 18):
        return struct.unpack("<Q", reader.bytes(8))[0]
    if well_known_type == 16:
        return reader.bytes(payload).decode("utf-8", errors="replace")
    if well_known_type == 17:
        return struct.unpack("<q", reader.bytes(8))[0] / 65536
    if well_known_type == 19:
        return struct.unpack("<i", reader.bytes(4))[0] / 65536
    if well_known_type == 15:
        return str(uuid.UUID(bytes_le=reader.bytes(16)))
    if well_known_type == 12:
        return struct.unpack("<d", reader.bytes(8))[0]
    if well_known_type == 13:
        return struct.unpack("<f", reader.bytes(4))[0]
    if well_known_type == 14:
        return reader.bytes(16)
    raise ValueError(f"Unsupported CERIMAL primitive type: {well_known_type}")


def _read_enum_value(reader: "_Reader", underlying: str) -> int:
    return {
        "u8": lambda: reader.u8(),
        "i8": lambda: struct.unpack("<b", reader.bytes(1))[0],
        "u16": lambda: struct.unpack("<H", reader.bytes(2))[0],
        "i16": lambda: struct.unpack("<h", reader.bytes(2))[0],
        "u32": lambda: struct.unpack("<I", reader.bytes(4))[0],
        "i32": lambda: struct.unpack("<i", reader.bytes(4))[0],
        "u64": lambda: struct.unpack("<Q", reader.bytes(8))[0],
        "i64": lambda: struct.unpack("<q", reader.bytes(8))[0],
    }[underlying]()


def _needs_tag(type_ref: _TypeRef, schema: _Schema) -> bool:
    if type_ref.kind == "primitive":
        return type_ref.value == 16
    if type_ref.kind == "array":
        return True
    if type_ref.kind in ("list", "map"):
        return False
    if type_ref.kind == "named" and isinstance(type_ref.value, bytes):
        type_def = schema.type_defs.get(type_ref.value)
        return type_def is None or type_def.kind == 0
    return True


def _read_base_type_ref(reader: "_Reader") -> _TypeRef | None:
    size_and_flags = reader.u32()
    size = size_and_flags & 0x00FF_FFFF
    has_base = bool(size_and_flags & 0x0100_0000)
    end = reader.offset + max(size - 4, 0)
    base_ref = _read_type_ref(reader) if has_base else None
    reader.offset = end
    return base_ref


def _read_type_ref(reader: "_Reader") -> _TypeRef:
    header = reader.u8()
    kind = header & 0x03
    payload = header >> 3
    if kind == 0:
        return _TypeRef("primitive", payload)
    if kind == 1:
        return _TypeRef("array", payload, _read_type_ref(reader))
    if kind == 2:
        return _TypeRef("type_arg", payload)
    guid = reader.bytes(16)
    return _TypeRef("named", guid, type_args=tuple(_read_type_ref(reader) for _ in range(payload)))


def _find(node: Any, path: str) -> Any:
    current = node
    for part in path.split("."):
        if current is None:
            return None
        name, indexes = _split_path_part(part)
        if name:
            current = current.get(name) if isinstance(current, dict) else None
        for index in indexes:
            current = current[index] if isinstance(current, list) and index < len(current) else None
    return current


def _split_path_part(part: str) -> tuple[str, list[int]]:
    name = part.split("[", 1)[0]
    indexes = [int(match) for match in re.findall(r"\[(\d+)\]", part)]
    return name, indexes


def _node_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _node_guid(value: Any) -> str:
    return str(value) if isinstance(value, int) and value else ""


def _blank_zero_guid(value: str) -> str:
    return "" if value == "0" else value


def _guid_list(node: Any, guid_path: str) -> list[str]:
    return [guid for item in _as_list(node) if (guid := _node_guid(_find(item, guid_path)))]


def _gem_guids(node: Any) -> list[str]:
    # No save with a placed gem was seen yet, so the name of the field that holds the gem is not known.
    return [
        guid
        for gem in _as_list(node)
        if (guid := _node_guid(_find(gem, "Id")) or next(iter(_guid_list(_as_values(gem), "Id")), ""))
    ]


def _as_values(node: Any) -> list[Any]:
    return list(node.values()) if isinstance(node, dict) else []


def _enchantment_entries(node: Any) -> list[tuple[str, str | None, int, int | None]]:
    entries: list[tuple[str, str | None, int, int | None]] = []
    for item in _as_list(node):
        guid = _node_guid(_find(item, "Asset.Id"))
        if not guid:
            continue
        stored_quality = _find(item, "Quality")
        quality = None if stored_quality is None else str(stored_quality)
        entries.append(
            (guid, quality, _node_int(_find(item, "ExaltStacks")) or 0, _node_int(_find(item, "Level")))
        )
    return entries


def _as_list(node: Any) -> list[Any]:
    if isinstance(node, list):
        return node
    if isinstance(node, dict) and isinstance(node.get("$list0"), list):
        return node["$list0"]
    return []


def _read_7bit_string(data: bytes, offset: int) -> tuple[str, int]:
    length, offset = _read_7bit_int(data, offset)
    end = offset + length
    if end > len(data):
        raise ValueError("Truncated CERIMAL schema string")
    return data[offset:end].decode("utf-8"), end


def _read_type_ref_guid(data: bytes, offset: int) -> tuple[bytes | None, int]:
    if offset >= len(data):
        raise ValueError("Truncated CERIMAL TypeRef")
    header = data[offset]
    offset += 1
    kind = header & 0x03
    payload = header >> 3
    if kind == 0:
        return None, offset
    if kind == 1:
        return _read_type_ref_guid(data, offset)
    if kind == 2:
        return None, offset
    if offset + 16 > len(data):
        raise ValueError("Truncated CERIMAL named TypeRef")
    guid = data[offset : offset + 16]
    offset += 16
    for _ in range(payload):
        _, offset = _read_type_ref_guid(data, offset)
    return guid, offset


def _read_backref_table(data: bytes, offset: int) -> tuple[list[int], int]:
    count, offset = _read_7bit_int(data, offset)
    offsets: list[int] = []
    for _ in range(count):
        value, offset = _read_7bit_int(data, offset)
        offsets.append(value)
    return offsets, offset


def _read_7bit_int(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    shift = 0
    for _ in range(5):
        if offset >= len(data):
            raise ValueError("Truncated CERIMAL 7-bit integer")
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, offset
        shift += 7
    raise ValueError("CERIMAL 7-bit integer is too long")
