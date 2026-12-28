from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path
from typing import Any

from .database import (
    catalogue_enchantment_asset_guid_index,
    catalogue_item_asset_guid_index,
    merchant_sources,
    record_game_build,
    replace_class_progress,
    recorded_game_build,
    upsert_owned_item,
)
from .cerimal import (
    class_progress_from_cerimal_document,
    inventory_snapshots_from_cerimal_document,
    parse_cerimal_documents,
    realm_progress_from_cerimal_document,
)
from .game_rules import value_at_level
from .merchants import Merchants
from .modifier_metadata import infer_polarity
from .owned_display import _format_numeric
from .file_safety import copy_source_file, remove_older_copies
from .item_history import record_item_history
from .game_build import find_save_dictionary, save_build_number


DECODED_INVENTORY_NOTE = "Decoded CERIMAL item instance."
GENERATED_ACTIVITY_REWARD_NOTE = (
    "Decoded bounty/challenge reward entry; item is not confirmed owned inventory/storage."
)
SAVE_IMPORT_MAX_BYTES = 25_000_000
QUALITY_DIVISOR = 281_470_681_808_896
QUALITY_FIXED_ONE = 65_536
RARITY_STATES = {
    0: "common",
    1: "magical",
    2: "plagued",
    3: "legendary",
}


class UnreadableSave(ValueError):
    """The app cannot decode this save, so it shows nothing from it."""


def _owned_id(source_identity: Path | str, identifier: str, position: object) -> str:
    digest = hashlib.sha1(f"{source_identity}:{identifier}:{position}".encode("utf-8")).hexdigest()
    return f"owned:{digest}"


def inventory_snapshot_owned_candidates(
    source_copy: Path,
    *,
    import_run_id: str,
    inventory_items: list[dict[str, Any]],
    catalogue_asset_guid_items: list[dict[str, object]],
    catalogue_asset_guid_enchantments: list[dict[str, object]],
    source_identity: Path | str | None = None,
) -> list[dict[str, object]]:
    stable_source_identity = source_identity or source_copy
    items_by_guid = _records_by_asset_guid(catalogue_asset_guid_items)
    enchantments_by_guid = _records_by_asset_guid(catalogue_asset_guid_enchantments)
    candidates: list[dict[str, object]] = []

    for fallback_index, snapshot in enumerate(inventory_items):
        asset_guid = _int_or_none(snapshot.get("assetGuid"))
        item = items_by_guid.get(asset_guid) if asset_guid is not None else None
        catalogue_id = item.get("catalogue_id") if item else None
        if asset_guid is None or not catalogue_id:
            continue

        index = _int_or_none(snapshot.get("index"))
        if index is None:
            index = fallback_index
        item_path = str(snapshot.get("itemPath") or f"Inventory[{index}]")
        identifier = f"assetGuid:{asset_guid}"
        raw_fields = {
            "asset_guid": asset_guid,
            "source_file_name": source_copy.name,
            "itemPath": item_path,
            "rarityNum": snapshot.get("rarityNum"),
            "itemLevel": {"status": "decoded", "value": snapshot.get("level")},
            "itemState": {"status": "decoded", "value": _rarity_state(snapshot.get("rarityNum"))},
            "stats": {"status": "decoded", "values": _inventory_stats(snapshot)},
        }
        if storage_kind := str(snapshot.get("storageKind") or ""):
            raw_fields["storageKind"] = storage_kind
        if storage_label := str(snapshot.get("storageLabel") or ""):
            raw_fields["storageLabel"] = storage_label
        raw_fields.update(snapshot.get("source") or {})
        if activity_guid := str(snapshot.get("activityGuid") or ""):
            raw_fields["activityGuid"] = activity_guid
        if source_guids := snapshot.get("sourceGuids"):
            raw_fields["sourceGuids"] = source_guids
        if (creation_level := _int_or_none(snapshot.get("creationLevel"))) is not None:
            raw_fields["creationLevel"] = creation_level
        if (seed := _int_or_none(snapshot.get("seed"))) is not None:
            raw_fields["seed"] = seed
        for field, key in (("potential", "potential"), ("gemSlots", "gemSlots"), ("reRollCount", "reRollCount"), ("gemGuids", "gems"), ("runeGuids", "runes")):
            if value := snapshot.get(field):
                raw_fields[key] = value
        if trait_guid := _int_or_none(snapshot.get("traitGuid")):
            raw_fields["traitGuid"] = str(trait_guid)
        candidates.append(
            {
                "owned_id": _owned_id(stable_source_identity, identifier, item_path),
                "import_run_id": import_run_id,
                "source_file_copy": str(source_copy),
                "source_location": item_path,
                "raw_identifiers": [identifier],
                "raw_fields": raw_fields,
                "catalogue_id": str(catalogue_id),
                "quantity": _int_or_none(snapshot.get("stackCount")),
                "modifier_rolls": [
                    *_snapshot_modifier_rolls(
                        snapshot,
                        enchantments_by_guid,
                        two_handed=bool(item.get("two_handed")),
                    ),
                    *_snapshot_trait_rolls(snapshot, enchantments_by_guid),
                ],
                "parser_confidence": _snapshot_parser_confidence(snapshot),
                "notes": _snapshot_note(snapshot),
            }
        )

    return candidates


def parse_decoded_cerimal_inventory_candidates(
    source_copy: Path,
    *,
    import_run_id: str,
    catalogue_asset_guid_items: list[dict[str, object]],
    catalogue_asset_guid_enchantments: list[dict[str, object]],
    source_identity: Path | str | None = None,
    cerimal_dictionary: bytes | None = None,
    merchants: Merchants = Merchants(),
) -> list[dict[str, object]]:
    inventory_items: list[dict[str, Any]] = []
    try:
        for document in parse_cerimal_documents(source_copy.read_bytes()):
            activity_statuses, world_events = realm_progress_from_cerimal_document(document, cerimal_dictionary)
            closed_shops = merchants.closed_shops(world_events)
            snapshots = [
                {**snapshot, "source": merchants.describe(snapshot, activity_statuses)}
                for snapshot in inventory_snapshots_from_cerimal_document(document, cerimal_dictionary)
            ]
            inventory_items.extend(
                snapshot for snapshot in snapshots if snapshot["source"].get("merchant") not in closed_shops
            )
    except (KeyError, ValueError) as error:
        raise UnreadableSave(
            f"{source_copy.name} cannot be read. The file is damaged, or it is from another version of the game."
        ) from error

    return inventory_snapshot_owned_candidates(
        source_copy,
        import_run_id=import_run_id,
        inventory_items=inventory_items,
        catalogue_asset_guid_items=catalogue_asset_guid_items,
        catalogue_asset_guid_enchantments=catalogue_asset_guid_enchantments,
        source_identity=source_identity,
    )


def _cerimal_dictionary_ids(files: list[Path]) -> set[int]:
    dictionary_ids: set[int] = set()
    for path in files:
        try:
            dictionary_ids.update(document.dictionary_id for document in parse_cerimal_documents(path.read_bytes()))
        except (OSError, ValueError):
            continue
    return dictionary_ids - {0}


def _installed_cerimal_dictionary(files: list[Path], game_install: Path | None) -> bytes | None:
    if game_install is None:
        return None
    for dictionary_id in _cerimal_dictionary_ids(files):
        if dictionary := find_save_dictionary(game_install, dictionary_id):
            return dictionary
    return None


def _load_cerimal_dictionary(imports_root: Path) -> bytes | None:
    candidates = []
    if path := os.environ.get("WICKED_CERIMAL_ZSTD_DICT"):
        candidates.append(Path(path))
    candidates.extend(
        [
            imports_root.parent / "private" / "cerimal_zstd.dict",
            imports_root.parent / "cerimal_zstd.dict",
        ]
    )
    worktree_root = imports_root.parent.parent
    if worktree_root.parent.name == ".worktrees":
        candidates.extend(
            [
                worktree_root.parent.parent / "data" / "private" / "cerimal_zstd.dict",
                worktree_root.parent.parent / "data" / "cerimal_zstd.dict",
            ]
        )
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.read_bytes()
        except OSError:
            continue
    return None


def _records_by_asset_guid(records: list[dict[str, object]]) -> dict[int, dict[str, object]]:
    return {guid: record for record in records if (guid := _int_or_none(record.get("asset_guid"))) is not None}


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or value in ("", None):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _rarity_state(rarity_num: Any) -> str | None:
    return RARITY_STATES.get(_int_or_none(rarity_num))


def _inventory_stats(snapshot: dict[str, Any]) -> dict[str, int]:
    stats: dict[str, int] = {}
    for source_key, display_key in (
        ("durability", "durability"),
        ("stackCount", "stackCount"),
        ("slotNum", "slot"),
    ):
        value = _int_or_none(snapshot.get(source_key))
        if value is not None and value >= 0:
            stats[display_key] = value
    return stats


def _snapshot_parser_confidence(snapshot: dict[str, Any]) -> float:
    if snapshot.get("storageKind") == "generated_activity_reward":
        return 0.2
    return 0.95


def _snapshot_note(snapshot: dict[str, Any]) -> str:
    if snapshot.get("storageKind") == "generated_activity_reward":
        return GENERATED_ACTIVITY_REWARD_NOTE
    return DECODED_INVENTORY_NOTE


def _snapshot_modifier_rolls(
    snapshot: dict[str, Any],
    enchantments_by_guid: dict[int, dict[str, object]],
    *,
    two_handed: bool = False,
) -> list[dict[str, object]]:
    qualities, levels, exalt_stacks = (
        snapshot.get(field) or [] for field in ("enchantmentQualities", "enchantmentLevels", "enchantmentExaltStacks")
    )
    rolls: list[dict[str, object]] = []
    for index, guid in enumerate(snapshot.get("enchantmentGuids") or []):
        enchantment = enchantments_by_guid.get(_int_or_none(guid))
        if enchantment is None:
            continue
        roll = {
            **_text_roll(enchantment, f"inventory-enchantment:{index}"),
            "exaltStacks": _int_or_none(_at(exalt_stacks, index)),
        }
        level, quality = _int_or_none(_at(levels, index)), _at(qualities, index)
        if level is not None and enchantment.get("valueCurve"):
            roll.update(_level_fields(enchantment, level, roll["exaltStacks"], two_handed))
        elif quality is not None:
            roll.update(_quality_fields(quality))
        rolls.append(roll)
    return rolls


def _at(values: list[Any], index: int) -> Any:
    return values[index] if index < len(values) else None


def _snapshot_trait_rolls(
    snapshot: dict[str, Any],
    enchantments_by_guid: dict[int, dict[str, object]],
) -> list[dict[str, object]]:
    trait = enchantments_by_guid.get(_int_or_none(snapshot.get("traitGuid")))
    return [] if trait is None else [_text_roll(trait, "inventory-trait")]


def _text_roll(enchantment: dict[str, object], source_location: str) -> dict[str, object]:
    template = enchantment.get("template")
    return {
        "display_name": enchantment.get("display_name"),
        "template": template,
        "polarity": infer_polarity(template),
        "fixed": bool(template) and "{" not in template,
        "raw_identifiers": enchantment.get("raw_identifiers"),
        "source_location": source_location,
        "value_text": None,
        "currentValue": None,
        "decodeStatus": "owned_roll_not_decoded",
    }


def _quality_fields(raw_quality: Any) -> dict[str, object]:
    raw = _int_or_none(raw_quality) or 0
    fixed = raw // QUALITY_DIVISOR if raw else 0
    normalized = min(1.0, fixed / QUALITY_FIXED_ONE) if fixed else 0.0
    percent = round(normalized * 100, 2)
    return {
        "qualityRaw": str(raw),
        "qualityFixed": fixed,
        "qualityNormalized": normalized,
        "qualityPercent": percent,
        "value_text": f"Quality {percent:g}%",
        "decodeStatus": "decoded",
    }


def _level_fields(
    enchantment: dict[str, object], level: int, exalt_stacks: int | None, two_handed: bool
) -> dict[str, object]:
    fields = {
        "enchantmentLevel": level,
        "polarity": None,  # the word "reduced" does not make a value bad: a reduced cost is good
        **{field: enchantment.get(field) for field in ("range", "valueKind", "qualityDirection")},
    }
    value = value_at_level(enchantment["valueCurve"], level)
    value_text = _format_numeric(value, enchantment.get("valueKind"))
    # How exalting and two-handed doubling change the shown value is not proven yet.
    unproven_bonus = [
        *(["exalted"] if exalt_stacks else []),
        *(["two-handed"] if two_handed and enchantment.get("doublesOnTwoHanded") else []),
    ]
    if unproven_bonus:
        return {**fields, "baseValueText": f"{value_text} before the {' and '.join(unproven_bonus)} bonus"}
    return {**fields, "currentValue": value, "value_text": value_text, "decodeStatus": "decoded"}


def import_save_files(
    connection,
    imports_root: Path,
    files: list[Path],
    *,
    game_install: Path | None = None,
) -> dict[str, object]:
    import_run_id = f"save-import:{uuid.uuid4()}"
    copied_payload: list[dict[str, object]] = []
    owned_candidates: list[dict[str, object]] = []
    catalogue_asset_guid_items = catalogue_item_asset_guid_index(connection)
    catalogue_asset_guid_enchantments = catalogue_enchantment_asset_guid_index(connection)
    activity_names, trade_costs, first_talks = merchant_sources(connection)
    merchants = Merchants(
        activity_names,
        trade_costs,
        {item["asset_guid"]: str(item["display_name"]) for item in catalogue_asset_guid_items},
        first_talks,
    )
    cerimal_dictionary = _installed_cerimal_dictionary(files, game_install) or _load_cerimal_dictionary(imports_root)
    warnings = []
    save_build = max((build for path in files if (build := save_build_number(path)) is not None), default=None)
    catalogue_build = recorded_game_build(connection, "catalogue")
    if None not in (save_build, catalogue_build) and save_build != catalogue_build:
        warnings.append(
            f"The catalogue is from game build {catalogue_build}, but these saves are from build {save_build}. "
            "Item names and values can be wrong until both use the same build."
        )

    try:
        for source in files:
            source_identity = source.expanduser().resolve(strict=True)
            copied = copy_source_file(source_identity, imports_root, source_kind="save", max_bytes=SAVE_IMPORT_MAX_BYTES)
            copied_payload.append(
                {
                    "originalPath": str(copied.original_path),
                    "copiedPath": str(copied.copied_path),
                    "sizeBytes": copied.size_bytes,
                    "sourceKind": copied.source_kind,
                }
            )

            decoded_candidates = parse_decoded_cerimal_inventory_candidates(
                copied.copied_path,
                import_run_id=import_run_id,
                catalogue_asset_guid_items=catalogue_asset_guid_items,
                catalogue_asset_guid_enchantments=catalogue_asset_guid_enchantments,
                source_identity=source_identity,
                cerimal_dictionary=cerimal_dictionary,
                merchants=merchants,
            )
            owned_candidates.extend(decoded_candidates)
            copied_payload[-1]["decodedItems"] = len(decoded_candidates)
    except Exception:
        remove_new_copies(copied_payload)
        raise

    record_game_build(connection, "import", save_build)
    connection.execute("delete from owned_items")
    for copied in copied_payload:
        if progress := _class_progress(Path(copied["copiedPath"]), cerimal_dictionary):
            replace_class_progress(connection, progress)
    for candidate in owned_candidates:
        upsert_owned_item(connection, candidate, commit=False)

    record_item_history(connection, files, max(path.stat().st_mtime for path in files))
    connection.commit()

    return {
        "importRunId": import_run_id,
        "copied": copied_payload,
        "ownedCandidates": len(owned_candidates),
        "decoder": {
            "cerimalDictionaryLoaded": cerimal_dictionary is not None,
            "decodedCandidates": len(owned_candidates),
        },
        "warnings": warnings,
    }


def remove_new_copies(copied_payload: list[dict[str, object]]) -> None:
    for copied in copied_payload:
        Path(copied["copiedPath"]).unlink(missing_ok=True)


def keep_only_new_copies(copied_payload: list[dict[str, object]]) -> None:
    for copied in copied_payload:
        remove_older_copies(Path(copied["copiedPath"]), Path(copied["originalPath"]))


def _class_progress(source_copy: Path, cerimal_dictionary: bytes | None) -> list[dict[str, Any]]:
    try:
        documents = parse_cerimal_documents(source_copy.read_bytes())
        return [entry for document in documents for entry in class_progress_from_cerimal_document(document, cerimal_dictionary)]
    except ValueError:
        return []
