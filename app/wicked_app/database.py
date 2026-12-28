from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from .game_rules import GAME_RULES_RANGE_SOURCE
from .merchants import MERCHANT_STORAGE_KINDS
from .modifier_metadata import canonical_modifier_ref, is_effectively_fixed_modifier
from .owned_display import build_owned_item_display


DEFAULT_CATEGORIES: tuple[tuple[str, str, str], ...] = (
    ("weapons", "Weapons", "equipment"),
    ("shields", "Shields", "equipment"),
    ("quivers", "Quivers", "equipment"),
    ("rings", "Rings", "equipment"),
    ("armor", "Armor", "equipment"),
    ("enchantments", "Enchantments", "modifier"),
    ("gems", "Gems", "modifier"),
    ("runes", "Runes", "modifier"),
    ("facets", "Facets", "modifier"),
    ("food", "Food", "consumable"),
    ("quick-items", "Quick Items", "consumable"),
    ("throwable-items", "Throwable Items", "consumable"),
    ("ingredients", "Ingredients", "material"),
    ("resources", "Resources", "material"),
    ("refined-resources", "Refined Resources", "material"),
    ("components", "Components", "material"),
    ("fuels", "Fuels", "material"),
    ("embers", "Embers", "material"),
    ("keys", "Keys", "misc"),
    ("quest-items", "Quest Items", "misc"),
    ("other-items", "Other Items", "misc"),
    ("recipes", "Crafting Recipes", "crafting"),
    ("tools", "Tools", "tool"),
    ("house-items", "House Items", "housing"),
)
SEARCH_LIMIT_MAX = 5000
DIAGNOSTIC_SOURCE_LOCATION_PREFIXES = ("byte:", "assetguid@byte:", "persistentiteminstance@byte:")
TRUSTED_OWNED_CONFIDENCE = 0.5
EQUIPMENT_ITEM_CATEGORIES = {"armor", "quivers", "rings", "shields", "weapons"}


class Connection(sqlite3.Connection):
    _in_transaction_block = False

    def commit(self) -> None:
        if not self._in_transaction_block:
            super().commit()

    @contextmanager
    def all_or_nothing(self) -> Iterator[Connection]:
        """Save everything at the end, or nothing after an error. Commits inside the block wait for the end."""
        self._in_transaction_block = True
        try:
            yield self
        except BaseException:
            self.rollback()
            raise
        finally:
            self._in_transaction_block = False
        self.commit()


def connect_database(path: Path) -> Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, check_same_thread=False, factory=Connection)
    connection.execute("pragma foreign_keys = on")
    connection.execute("pragma busy_timeout = 30000")
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(connection: sqlite3.Connection) -> None:
    if connection.row_factory is None:
        connection.row_factory = sqlite3.Row
    connection.execute("pragma journal_mode = wal")  # pages can read while an update is written
    connection.executescript(
        """
        create table if not exists options (
            name text primary key,
            is_on integer not null
        );
        create table if not exists item_history (
            scope text not null,
            item_key text not null,
            quantity integer not null,
            first_seen real,
            primary key (scope, item_key)
        );
        create table if not exists item_categories (
            slug text primary key,
            display_name text not null,
            group_name text not null
        );

        create table if not exists catalogue_items (
            catalogue_id text primary key,
            record_type text not null,
            display_name text not null,
            category_slug text,
            subcategory text,
            item_type text,
            equipment_slot text,
            image_path text,
            raw_identifiers text not null default '[]',
            modifier_data text not null default '{}',
            source_metadata text not null default '{}',
            extraction_status text not null,
            search_text text not null,
            foreign key(category_slug) references item_categories(slug)
        );

        create table if not exists owned_items (
            owned_id text primary key,
            import_run_id text not null,
            source_file_copy text not null,
            source_location text not null,
            raw_identifiers text not null default '[]',
            raw_fields text not null default '{}',
            catalogue_id text,
            quantity integer,
            modifier_rolls text not null default '[]',
            parser_confidence real not null,
            notes text not null default '',
            search_text text not null,
            foreign key(catalogue_id) references catalogue_items(catalogue_id)
        );

        create table if not exists game_build_stamps (
            subject text primary key,
            build integer
        );

        create table if not exists merchant_activities (
            guid text primary key,
            name text not null
        );

        create table if not exists activities (
            guid text primary key,
            name text not null,
            area text,
            goal text,
            picture text
        );

        create table if not exists merchant_trade_costs (
            guid text primary key,
            cost text not null
        );

        create table if not exists merchant_first_talks (
            guid text primary key,
            talks text not null
        );

        create table if not exists character_classes (
            number integer primary key,
            name text not null,
            traits text not null,
            runes text not null
        );

        create table if not exists class_progress (
            number integer primary key,
            points integer not null,
            earned integer not null,
            unlocked text not null
        );

        create table if not exists builds (
            id integer primary key,
            name text not null,
            pieces text not null,
            active integer not null default 0
        );

        create table if not exists catalogue_local_fact (
            catalogue_id text not null,
            identifier_type text not null,
            identifier_value text not null,
            source text not null default '',
            metadata text not null default '{}',
            primary key(catalogue_id, identifier_type, identifier_value),
            foreign key(catalogue_id) references catalogue_items(catalogue_id) on delete cascade
        );

        create table if not exists catalogue_enchantment_modifier_bridge (
            save_enchantment_asset_guid text primary key,
            enchantment_catalogue_id text,
            enchantment_id text,
            modifier_catalogue_id text,
            modifier_asset_guid text,
            linked_enchantment_ref text,
            description_id text,
            match_method text not null,
            foreign key(enchantment_catalogue_id) references catalogue_items(catalogue_id) on delete cascade,
            foreign key(modifier_catalogue_id) references catalogue_items(catalogue_id) on delete cascade
        );

        create index if not exists idx_owned_items_catalogue_id
        on owned_items(catalogue_id);

        create index if not exists idx_catalogue_items_record_category_name
        on catalogue_items(record_type, category_slug, display_name);

        create index if not exists idx_catalogue_local_fact_lookup
        on catalogue_local_fact(identifier_type, identifier_value);

        create index if not exists idx_catalogue_enchantment_modifier_bridge_modifier_catalogue_id
        on catalogue_enchantment_modifier_bridge(modifier_catalogue_id);
        """
    )
    connection.executemany(
        """
        insert or ignore into item_categories (slug, display_name, group_name)
        values (?, ?, ?)
        """,
        DEFAULT_CATEGORIES,
    )
    connection.executemany(
        """
        insert or ignore into catalogue_items (
            catalogue_id,
            record_type,
            display_name,
            category_slug,
            raw_identifiers,
            source_metadata,
            extraction_status,
            search_text
        )
        values (?, 'category', ?, ?, ?, ?, 'seeded', ?)
        """,
        [
            (
                f"category:{slug}",
                display_name,
                slug,
                json.dumps([slug]),
                json.dumps({"source": "project-category-taxonomy"}),
                f"{display_name} {slug} {group_name}".lower(),
            )
            for slug, display_name, group_name in DEFAULT_CATEGORIES
        ],
    )
    _refresh_derived_fact_tables(connection)
    rebuild_catalogue_enchantment_modifier_bridge(connection)
    connection.commit()


def upsert_catalogue_item(connection: sqlite3.Connection, item: dict[str, Any]) -> None:
    raw_identifiers = json.dumps(item.get("raw_identifiers", []), ensure_ascii=False)
    modifier_data = json.dumps(item.get("modifier_data", {}), ensure_ascii=False)
    source_metadata = json.dumps(item.get("source_metadata", {}), ensure_ascii=False)
    search_text = " ".join(
        [
            str(item["display_name"]),
            str(item.get("category_slug") or ""),
            " ".join(item.get("raw_identifiers", [])),
        ]
    ).lower()
    connection.execute(
        """
        insert into catalogue_items (
            catalogue_id, record_type, display_name, category_slug, subcategory,
            item_type, equipment_slot, image_path, raw_identifiers, modifier_data,
            source_metadata, extraction_status, search_text
        )
        values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        on conflict(catalogue_id) do update set
            record_type=excluded.record_type,
            display_name=excluded.display_name,
            category_slug=excluded.category_slug,
            subcategory=excluded.subcategory,
            item_type=excluded.item_type,
            equipment_slot=excluded.equipment_slot,
            image_path=excluded.image_path,
            raw_identifiers=excluded.raw_identifiers,
            modifier_data=excluded.modifier_data,
            source_metadata=excluded.source_metadata,
            extraction_status=excluded.extraction_status,
            search_text=excluded.search_text
        """,
        (
            item["catalogue_id"],
            item.get("record_type", "raw-local-candidate"),
            item["display_name"],
            item.get("category_slug"),
            item.get("subcategory"),
            item.get("item_type"),
            item.get("equipment_slot"),
            item.get("image_path"),
            raw_identifiers,
            modifier_data,
            source_metadata,
            item.get("extraction_status", "unknown"),
            search_text,
        ),
    )
    _replace_catalogue_local_facts(connection, item)
    connection.commit()


def upsert_owned_item(
    connection: sqlite3.Connection,
    item: dict[str, Any],
    *,
    commit: bool = True,
    lookup_cache: dict[tuple[str, str | None], dict[str, Any] | None] | None = None,
) -> None:
    normalized_modifier_rolls, _ = _normalize_owned_modifier_rolls(
        connection,
        item.get("modifier_rolls", []),
        lookup_cache=lookup_cache,
    )
    item = {**item, "modifier_rolls": normalized_modifier_rolls}
    raw_identifiers = json.dumps(item.get("raw_identifiers", []), ensure_ascii=False)
    raw_fields = json.dumps(item.get("raw_fields", {}), ensure_ascii=False)
    modifier_rolls = json.dumps(item.get("modifier_rolls", []), ensure_ascii=False)
    search_text = " ".join(
        [
            " ".join(str(identifier) for identifier in item.get("raw_identifiers", [])),
            str(item.get("source_location") or ""),
            str(item.get("notes") or ""),
        ]
    ).lower()
    connection.execute(
        """
        insert into owned_items (
            owned_id, import_run_id, source_file_copy, source_location,
            raw_identifiers, raw_fields, catalogue_id, quantity, modifier_rolls,
            parser_confidence, notes, search_text
        )
        values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        on conflict(owned_id) do update set
            import_run_id=excluded.import_run_id,
            source_file_copy=excluded.source_file_copy,
            source_location=excluded.source_location,
            raw_identifiers=excluded.raw_identifiers,
            raw_fields=excluded.raw_fields,
            catalogue_id=excluded.catalogue_id,
            quantity=excluded.quantity,
            modifier_rolls=excluded.modifier_rolls,
            parser_confidence=excluded.parser_confidence,
            notes=excluded.notes,
            search_text=excluded.search_text
        """,
        (
            item["owned_id"],
            item["import_run_id"],
            str(item["source_file_copy"]),
            str(item["source_location"]),
            raw_identifiers,
            raw_fields,
            item.get("catalogue_id"),
            item.get("quantity"),
            modifier_rolls,
            float(item["parser_confidence"]),
            item.get("notes", ""),
            search_text,
        ),
    )
    if commit:
        connection.commit()


def _bounded_search_limit(limit: int) -> int:
    return min(max(int(limit), 1), SEARCH_LIMIT_MAX)


def _search_like_pattern(query: str) -> str:
    tokens = [token for token in re.split(r"\s+", str(query or "").strip().lower()) if token]
    return f"%{'%'.join(tokens)}%"


def find_catalogue_id_for_identifier(connection: sqlite3.Connection, identifier: str) -> str | None:
    for identifier_type, identifier_value in _catalogue_identifier_query_candidates(identifier):
        row = connection.execute(
            """
            select c.catalogue_id
            from catalogue_local_fact f
            join catalogue_items c on c.catalogue_id = f.catalogue_id
            where f.identifier_type = ?
              and f.identifier_value = ?
            order by
                case when c.record_type = 'category' then 1 else 0 end,
                c.display_name
            limit 1
            """,
            (identifier_type, identifier_value),
        ).fetchone()
        if row is not None:
            return str(row["catalogue_id"])
    rows = connection.execute(
        """
        select catalogue_id, raw_identifiers
        from catalogue_items
        where raw_identifiers like ?
        order by
            case when record_type = 'category' then 1 else 0 end,
            display_name
        """,
        (f"%{identifier}%",),
    ).fetchall()
    for row in rows:
        try:
            raw_identifiers = json.loads(row["raw_identifiers"])
        except json.JSONDecodeError:
            continue
        if identifier in raw_identifiers:
            return str(row["catalogue_id"])
    return None


def catalogue_item_asset_guid_index(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen_catalogue_ids: set[str] = set()
    for row in _catalogue_asset_guid_rows(connection, ("item",)):
        raw_identifiers = _decode_json_field(row["raw_identifiers"], [])
        try:
            guid_value = int(row["asset_guid"])
        except (TypeError, ValueError):
            continue
        catalogue_id = str(row["catalogue_id"])
        items.append(
            {
                "catalogue_id": catalogue_id,
                "display_name": row["display_name"],
                "category_slug": row["category_slug"],
                "asset_guid": guid_value,
                "raw_identifiers": raw_identifiers,
                "two_handed": bool(_decode_json_field(row["modifier_data"], {}).get("twoHanded")),
            }
        )
        seen_catalogue_ids.add(catalogue_id)

    rows = connection.execute(
        """
        select catalogue_id, display_name, category_slug, raw_identifiers
        from catalogue_items
        where record_type = 'item'
          and raw_identifiers like '%assetGuid:%'
        order by display_name
        """
    ).fetchall()
    for row in rows:
        if str(row["catalogue_id"]) in seen_catalogue_ids:
            continue
        raw_identifiers = _decode_json_field(row["raw_identifiers"], [])
        guid_value: int | None = None
        if isinstance(raw_identifiers, list):
            for identifier in raw_identifiers:
                if not isinstance(identifier, str) or not identifier.startswith("assetGuid:"):
                    continue
                try:
                    guid_value = int(identifier.split(":", 1)[1])
                except ValueError:
                    guid_value = None
                break
        if guid_value is None:
            continue
        items.append(
            {
                "catalogue_id": row["catalogue_id"],
                "display_name": row["display_name"],
                "category_slug": row["category_slug"],
                "asset_guid": guid_value,
                "raw_identifiers": raw_identifiers,
            }
        )
    return items


def catalogue_enchantment_asset_guid_index(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen_catalogue_ids: set[str] = set()
    for row in _catalogue_asset_guid_rows(connection, ("enchantment-ref", "enhancement", "modifier", "rune")):
        raw_identifiers = _decode_json_field(row["raw_identifiers"], [])
        modifier_data = _decode_json_field(row["modifier_data"], {})
        try:
            guid_value = int(row["asset_guid"])
        except (TypeError, ValueError):
            continue
        catalogue_id = str(row["catalogue_id"])
        items.append(
            {
                "catalogue_id": catalogue_id,
                "record_type": row["record_type"],
                "display_name": row["display_name"],
                "asset_guid": guid_value,
                "raw_identifiers": raw_identifiers,
                "enchantment_id": modifier_data.get("enchantmentId") if isinstance(modifier_data, dict) else None,
                "template": modifier_data.get("template") if isinstance(modifier_data, dict) else None,
                "descriptionId": modifier_data.get("descriptionId") if isinstance(modifier_data, dict) else None,
                "localizationId": modifier_data.get("localizationId") if isinstance(modifier_data, dict) else None,
                "range": modifier_data.get("range") if isinstance(modifier_data, dict) else None,
                "valueKind": modifier_data.get("valueKind") if isinstance(modifier_data, dict) else None,
                "polarity": modifier_data.get("polarity") if isinstance(modifier_data, dict) else None,
                "modifierSubtype": modifier_data.get("modifierSubtype") if isinstance(modifier_data, dict) else None,
                "facetEffects": modifier_data.get("facetEffects") if isinstance(modifier_data, dict) else None,
                "linkedEnchantmentRefs": modifier_data.get("linkedEnchantmentRefs") if isinstance(modifier_data, dict) else None,
                **_game_rules_fields(modifier_data),
            }
        )
        seen_catalogue_ids.add(catalogue_id)

    rows = connection.execute(
        """
        select catalogue_id, record_type, display_name, raw_identifiers, modifier_data
        from catalogue_items
        where record_type in ('enchantment-ref', 'enhancement', 'modifier', 'rune')
          and raw_identifiers like '%assetGuid:%'
        order by display_name
        """
    ).fetchall()
    for row in rows:
        if str(row["catalogue_id"]) in seen_catalogue_ids:
            continue
        raw_identifiers = _decode_json_field(row["raw_identifiers"], [])
        modifier_data = _decode_json_field(row["modifier_data"], {})
        guid_value: int | None = None
        if isinstance(raw_identifiers, list):
            for identifier in raw_identifiers:
                if not isinstance(identifier, str) or not identifier.startswith("assetGuid:"):
                    continue
                try:
                    guid_value = int(identifier.split(":", 1)[1])
                except ValueError:
                    guid_value = None
                break
        if guid_value is None:
            continue
        items.append(
            {
                "catalogue_id": row["catalogue_id"],
                "record_type": row["record_type"],
                "display_name": row["display_name"],
                "asset_guid": guid_value,
                "raw_identifiers": raw_identifiers,
                "enchantment_id": modifier_data.get("enchantmentId") if isinstance(modifier_data, dict) else None,
                "template": modifier_data.get("template") if isinstance(modifier_data, dict) else None,
                "descriptionId": modifier_data.get("descriptionId") if isinstance(modifier_data, dict) else None,
                "localizationId": modifier_data.get("localizationId") if isinstance(modifier_data, dict) else None,
                "range": modifier_data.get("range") if isinstance(modifier_data, dict) else None,
                "valueKind": modifier_data.get("valueKind") if isinstance(modifier_data, dict) else None,
                "polarity": modifier_data.get("polarity") if isinstance(modifier_data, dict) else None,
                "modifierSubtype": modifier_data.get("modifierSubtype") if isinstance(modifier_data, dict) else None,
                "facetEffects": modifier_data.get("facetEffects") if isinstance(modifier_data, dict) else None,
                "linkedEnchantmentRefs": modifier_data.get("linkedEnchantmentRefs") if isinstance(modifier_data, dict) else None,
                **_game_rules_fields(modifier_data),
            }
        )
    return items


def _game_rules_fields(modifier_data: Any) -> dict[str, Any]:
    if not _uses_game_rules(modifier_data):
        return {}
    return {
        field: modifier_data.get(field)
        for field in ("rangeSource", "qualityDirection", "valueCurve", "doublesOnTwoHanded")
    }


def _uses_game_rules(modifier_data: Any) -> bool:
    range_source = modifier_data.get("rangeSource") if isinstance(modifier_data, dict) else None
    return isinstance(range_source, dict) and range_source.get("source") == GAME_RULES_RANGE_SOURCE


def _metadata_for_roll(metadata: dict[str, Any], roll: dict[str, Any]) -> dict[str, Any]:
    # Enchantments can share a name but have different ranges, so a roll keeps the values of its own enchantment.
    if roll.get("enchantmentLevel") is not None and _uses_game_rules(roll):
        own_fields = ("display_name", "template", "range", "rangeSource", "valueKind", "qualityDirection")
        return {**metadata, **{field: roll.get(field) for field in own_fields}}
    # Rolls from older saves store a quality instead of a level; today's ranges are not proven for them.
    if roll.get("qualityNormalized") is None or not _uses_game_rules(metadata):
        return metadata
    return {**metadata, "range": None, "rangeSource": None, "valueKind": None, "qualityDirection": None}


def catalogue_enchantment_modifier_bridge_index(connection: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    try:
        rows = connection.execute(
            """
            select b.save_enchantment_asset_guid, b.enchantment_catalogue_id, b.enchantment_id,
                   b.modifier_catalogue_id, b.modifier_asset_guid,
                   b.linked_enchantment_ref, b.description_id, b.match_method,
                   c.display_name, c.raw_identifiers, c.modifier_data
            from catalogue_enchantment_modifier_bridge b
            left join catalogue_items c on c.catalogue_id = b.modifier_catalogue_id
            order by b.save_enchantment_asset_guid
            """
        ).fetchall()
    except sqlite3.OperationalError:
        return {}

    items: dict[int, dict[str, Any]] = {}
    for row in rows:
        try:
            save_guid = int(row["save_enchantment_asset_guid"])
        except (TypeError, ValueError):
            continue
        raw_identifiers = _decode_json_field(row["raw_identifiers"], [])
        modifier_data = _decode_json_field(row["modifier_data"], {})
        linked_refs = None
        if isinstance(modifier_data, dict):
            linked_refs = modifier_data.get("linkedEnchantmentRefs")
        if not isinstance(linked_refs, list):
            linked_refs = []
        if not linked_refs:
            for value in (row["linked_enchantment_ref"], row["enchantment_id"]):
                text = str(value or "").strip()
                if text:
                    linked_refs = [text]
                    break
        template = modifier_data.get("template") if isinstance(modifier_data, dict) else None
        value_kind = modifier_data.get("valueKind") if isinstance(modifier_data, dict) else None
        display_name = (
            row["display_name"]
            or _bridge_modifier_display_text(template)
            or row["linked_enchantment_ref"]
            or row["enchantment_id"]
        )
        range_data = modifier_data.get("range") if isinstance(modifier_data, dict) else None
        if not _is_modifier_range(range_data):
            range_data = None
        items[save_guid] = {
            "catalogue_id": row["modifier_catalogue_id"],
            "display_name": display_name,
            "asset_guid": int(row["modifier_asset_guid"]) if str(row["modifier_asset_guid"] or "").isdigit() else None,
            "raw_identifiers": raw_identifiers,
            "enchantment_id": row["enchantment_id"]
            or (modifier_data.get("enchantmentId") if isinstance(modifier_data, dict) else None),
            "template": template,
            "descriptionId": row["description_id"]
            or (modifier_data.get("descriptionId") if isinstance(modifier_data, dict) else None),
            "range": range_data,
            "valueKind": value_kind,
            "polarity": modifier_data.get("polarity") if isinstance(modifier_data, dict) else None,
            "modifierSubtype": (modifier_data.get("modifierSubtype") if isinstance(modifier_data, dict) else None) or "enchantment",
            "facetEffects": modifier_data.get("facetEffects") if isinstance(modifier_data, dict) else None,
            "linkedEnchantmentRefs": linked_refs,
            "bridgeMatchMethod": row["match_method"],
            "bridgeSourceAssetGuid": str(row["save_enchantment_asset_guid"]),
            "bridgeEnchantmentCatalogueId": row["enchantment_catalogue_id"],
        }
    return items


def search_owned_items(
    connection: sqlite3.Connection,
    query: str,
    limit: int = 50,
    *,
    include_diagnostics: bool = False,
) -> list[dict[str, Any]]:
    pattern = _search_like_pattern(query)
    safe_limit = _bounded_search_limit(limit)
    filters = [
        """(
              lower(o.search_text) like ?
           or lower(c.search_text) like ?
           or lower(c.catalogue_id) like ?
           or lower(c.display_name) like ?
           or lower(c.raw_identifiers) like ?
           or lower(o.modifier_rolls) like ?
        )"""
    ]
    params: list[Any] = [pattern, pattern, pattern, pattern, pattern, pattern]
    diagnostic_filter = (
        ""
        if include_diagnostics
        else (
            f"and o.catalogue_id is not null "
            f"and o.parser_confidence >= {TRUSTED_OWNED_CONFIDENCE} "
            "and coalesce(c.image_path, '') != '' "
            f"and {' and '.join(_diagnostic_source_location_clauses())}"
        )
    )
    where_clause = " and ".join(filters)
    params.append(safe_limit)
    rows = connection.execute(
        f"""
        select o.owned_id, o.import_run_id, o.source_file_copy, o.source_location,
               o.raw_identifiers, o.raw_fields, o.catalogue_id, o.quantity, o.modifier_rolls,
               o.parser_confidence, o.notes,
               c.display_name as catalogue_display_name,
               c.category_slug as catalogue_category_slug,
               c.subcategory as catalogue_subcategory,
               c.image_path as catalogue_image_path
        from owned_items o
        left join catalogue_items c on c.catalogue_id = o.catalogue_id
        where {where_clause}
        {diagnostic_filter}
        order by
            case when o.catalogue_id is null then 1 else 0 end,
            c.display_name collate nocase,
            o.source_location collate nocase
        limit ?
        """,
        params,
    ).fetchall()
    items = [
        _decode_json_fields(
            dict(row),
            ("raw_identifiers", []),
            ("raw_fields", {}),
            ("modifier_rolls", []),
        )
        for row in rows
    ]
    modifier_lookup_cache = _catalogue_modifier_lookup_cache(connection, include_enchantment_refs=True)
    for item in items:
        item["source_kind"] = _owned_source_kind(item.get("source_file_copy"), item.get("raw_fields"))
        item["trust_status"] = _owned_trust_status(item)
        item["display"] = _build_owned_display(connection, item, lookup_cache=modifier_lookup_cache)
    return items


def _normalize_storage_kind(raw_kind: Any) -> str | None:
    if not isinstance(raw_kind, str):
        return None
    normalized = raw_kind.strip().lower().replace("-", "_").replace(" ", "_")
    known_kinds = {*MERCHANT_STORAGE_KINDS, "generated_activity_reward", "character", "realm"}
    if normalized in known_kinds:
        return normalized
    if normalized.startswith("generated_activity_reward"):
        return "generated_activity_reward"
    if normalized.startswith("vendor_stock"):
        return "vendor_stock"
    if normalized.startswith("character"):
        return "character"
    if normalized.startswith("realm"):
        return "realm"
    return None


def owned_source_kind(source_file_copy: Any, raw_fields: Any = None) -> str:
    raw = raw_fields if isinstance(raw_fields, dict) else _decode_json_field(raw_fields, {})
    storage_kind = _normalize_storage_kind(raw.get("storageKind"))
    if storage_kind:
        return storage_kind
    if _is_diagnostic_source_location(raw.get("itemPath")):
        return "unknown"
    source_name = Path(str(source_file_copy or "")).name.lower()
    if "_character" in source_name or "character" in source_name:
        return "character"
    if "_realm" in source_name or "realm" in source_name:
        return "realm"
    return "unknown"


_JUNK_CATALOGUE_TOKENS: tuple[str, ...] = ("obsolete", "debug", "dummy", "test")


def _normalize_junk_catalogue_tokenized_terms(text: Any) -> set[str]:
    normalized = str(text or "")
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", normalized)
    return set(re.findall(r"[a-z0-9]+", normalized.lower()))


def _contains_junk_catalogue_token(text: Any) -> bool:
    tokens = _normalize_junk_catalogue_tokenized_terms(text)
    return any(token in tokens for token in _JUNK_CATALOGUE_TOKENS)


def _is_junk_catalogue_row(row: dict[str, Any]) -> bool:
    if _contains_junk_catalogue_token(row.get("display_name")):
        return True
    raw_identifiers = _decode_json_field(row.get("raw_identifiers"), [])
    if isinstance(raw_identifiers, list):
        for identifier in raw_identifiers:
            if _contains_junk_catalogue_token(identifier):
                return True
    return False


def _owned_source_kind(source_file_copy: Any, raw_fields: Any = None) -> str:
    return owned_source_kind(source_file_copy, raw_fields)


def _owned_trust_status(item: dict[str, Any]) -> str:
    if _is_diagnostic_source_location(item.get("source_location")):
        return "diagnostic"
    if (
        item.get("catalogue_id")
        and float(item.get("parser_confidence") or 0) >= TRUSTED_OWNED_CONFIDENCE
        and item.get("catalogue_image_path")
    ):
        return "trusted"
    return "diagnostic"


def _decode_json_field(value: Any, fallback: Any) -> Any:
    if isinstance(value, (list, dict)):
        return value
    if not isinstance(value, str):
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def _refresh_derived_fact_tables(connection: sqlite3.Connection) -> None:
    # ponytail: rebuild derived facts on startup; current catalogue/owned row counts are small enough that this is simpler than migrations.
    _refresh_catalogue_derived_facts(connection)
    _refresh_owned_derived_facts(connection)


def _refresh_catalogue_derived_facts(connection: sqlite3.Connection) -> None:
    rows = connection.execute(
        """
        select catalogue_id, record_type, display_name, category_slug, subcategory, item_type,
               equipment_slot, image_path, raw_identifiers, modifier_data, source_metadata, extraction_status
        from catalogue_items
        """
    ).fetchall()
    connection.execute("delete from catalogue_local_fact")
    for row in rows:
        item = _decode_json_fields(
            dict(row),
            ("raw_identifiers", []),
            ("modifier_data", {}),
            ("source_metadata", {}),
        )
        _replace_catalogue_local_facts(connection, item)


def _refresh_owned_derived_facts(connection: sqlite3.Connection) -> None:
    rows = connection.execute(
        """
        select owned_id, import_run_id, source_file_copy, source_location, raw_identifiers,
               raw_fields, catalogue_id, quantity, modifier_rolls, parser_confidence, notes
        from owned_items
        """
    ).fetchall()
    modifier_lookup_cache = _catalogue_modifier_lookup_cache(connection, include_enchantment_refs=True)
    modifier_updates: list[tuple[str, str]] = []
    for row in rows:
        item = _decode_json_fields(
            dict(row),
            ("raw_identifiers", []),
            ("raw_fields", {}),
            ("modifier_rolls", []),
        )
        normalized_modifier_rolls, changed = _normalize_owned_modifier_rolls(
            connection,
            item.get("modifier_rolls", []),
            lookup_cache=modifier_lookup_cache,
        )
        if changed:
            item["modifier_rolls"] = normalized_modifier_rolls
            modifier_updates.append(
                (
                    json.dumps(normalized_modifier_rolls, ensure_ascii=False),
                    str(item["owned_id"]),
                )
            )
    if modifier_updates:
        connection.executemany(
            """
            update owned_items
            set modifier_rolls = ?
            where owned_id = ?
            """,
            modifier_updates,
        )


def _replace_catalogue_local_facts(connection: sqlite3.Connection, item: dict[str, Any]) -> None:
    catalogue_id = str(item["catalogue_id"])
    connection.execute("delete from catalogue_local_fact where catalogue_id = ?", (catalogue_id,))
    facts = _catalogue_local_facts(item)
    if not facts:
        return
    connection.executemany(
        """
        insert or replace into catalogue_local_fact (
            catalogue_id, identifier_type, identifier_value, source, metadata
        )
        values (?, ?, ?, ?, ?)
        """,
        [
            (
                catalogue_id,
                fact["identifier_type"],
                fact["identifier_value"],
                fact["source"],
                json.dumps(fact["metadata"], ensure_ascii=False),
            )
            for fact in facts
        ],
    )


def rebuild_catalogue_enchantment_modifier_bridge(connection: sqlite3.Connection) -> None:
    """A save names an enchantment by the id of its reference. This finds the text and values that belong to it."""
    connection.execute("delete from catalogue_enchantment_modifier_bridge")
    lookup_cache = _catalogue_modifier_lookup_cache(connection)
    bridge_rows: list[tuple[Any, ...]] = []
    for row in catalogue_enchantment_asset_guid_index(connection):
        save_guid = str(row.get("asset_guid") or "").strip()
        if not save_guid or row.get("record_type") != "enchantment-ref":
            continue
        enchantment_id = str(row.get("enchantment_id") or "").strip()
        for match_method, ref in (("linkedEnchantmentRef", enchantment_id), ("descriptionId", str(row.get("descriptionId") or "").strip())):
            candidate = _catalogue_modifier_from_lookup_cache(lookup_cache, ref, modifier_type="enchantment") if ref else None
            if candidate is None:
                continue
            linked_enchantment_ref = _bridge_modifier_effect_ref(candidate)
            bridge_rows.append(
                (
                    save_guid,
                    row.get("catalogue_id"),
                    enchantment_id or linked_enchantment_ref,
                    candidate.get("catalogue_id"),
                    _bridge_modifier_asset_guid(candidate),
                    linked_enchantment_ref,
                    _bridge_modifier_description_id(candidate),
                    match_method,
                )
            )
            break
    connection.executemany(
        """
        insert or replace into catalogue_enchantment_modifier_bridge (
            save_enchantment_asset_guid,
            enchantment_catalogue_id,
            enchantment_id,
            modifier_catalogue_id,
            modifier_asset_guid,
            linked_enchantment_ref,
            description_id,
            match_method
        )
        values (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        bridge_rows,
    )


def _catalogue_local_facts(item: dict[str, Any]) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    for identifier in _string_list(item.get("raw_identifiers")):
        facts.extend(_facts_for_identifier_token(identifier, source="raw_identifiers"))
    source_metadata = item.get("source_metadata")
    if not isinstance(source_metadata, dict):
        source_metadata = _decode_json_field(source_metadata, {})
    if isinstance(source_metadata, dict):
        for identifier in _string_list(source_metadata.get("identifier")):
            facts.extend(_facts_for_identifier_token(identifier, source="source_metadata.identifier"))
        for identifier in _string_list(source_metadata.get("identifiers")):
            facts.extend(_facts_for_identifier_token(identifier, source="source_metadata.identifiers"))
    modifier_data = item.get("modifier_data")
    if not isinstance(modifier_data, dict):
        modifier_data = _decode_json_field(modifier_data, {})
    if isinstance(modifier_data, dict):
        for field_name, identifier_type in (
            ("enchantmentId", "enchantmentId"),
            ("localizationId", "localizationId"),
            ("descriptionId", "descriptionId"),
        ):
            value = str(modifier_data.get(field_name) or "").strip()
            if value:
                facts.append(
                    _local_fact_row(
                        identifier_type,
                        value,
                        source=f"modifier_data.{field_name}",
                    )
                )
        for value in _string_list(modifier_data.get("linkedEnchantmentRefs")):
            facts.append(
                _local_fact_row(
                    "linkedEnchantmentRef",
                    value,
                    source="modifier_data.linkedEnchantmentRefs",
                )
            )
    return _dedupe_local_facts(facts)


def _facts_for_identifier_token(identifier: str, *, source: str) -> list[dict[str, Any]]:
    stripped = str(identifier or "").strip()
    if not stripped:
        return []
    facts = [_local_fact_row("rawIdentifier", stripped, source=source)]
    typed_identifier = _typed_identifier_token(stripped)
    if typed_identifier is not None:
        identifier_type, identifier_value = typed_identifier
        facts.append(_local_fact_row(identifier_type, identifier_value, source=source, metadata={"original": stripped}))
    asset_guid = _asset_guid_value(stripped)
    if asset_guid and typed_identifier is None:
        facts.append(_local_fact_row("assetGuid", asset_guid, source=source, metadata={"original": stripped}))
    return facts


def _local_fact_row(
    identifier_type: str,
    identifier_value: str,
    *,
    source: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "identifier_type": str(identifier_type),
        "identifier_value": str(identifier_value),
        "source": str(source),
        "metadata": dict(metadata or {}),
    }


def _dedupe_local_facts(facts: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for fact in facts:
        identifier_type = str(fact.get("identifier_type") or "").strip()
        identifier_value = str(fact.get("identifier_value") or "").strip()
        if not identifier_type or not identifier_value:
            continue
        key = (identifier_type, identifier_value)
        if key in seen:
            continue
        seen.add(key)
        unique.append(
            {
                "identifier_type": identifier_type,
                "identifier_value": identifier_value,
                "source": str(fact.get("source") or ""),
                "metadata": fact.get("metadata") if isinstance(fact.get("metadata"), dict) else {},
            }
        )
    return unique


def _asset_guid_value(value: Any) -> str | None:
    stripped = str(value or "").strip()
    if not stripped:
        return None
    prefix, _, suffix = stripped.partition(":")
    if prefix in {"assetGuid", "armamentAssetGuid", "actionSelectionAssetGuid", "colliderAssetGuid"}:
        stripped = suffix.strip()
    if not stripped or not stripped.isdigit():
        return None
    return stripped


def _typed_identifier_token(value: Any) -> tuple[str, str] | None:
    stripped = str(value or "").strip()
    if not stripped or ":" not in stripped:
        return None
    prefix, suffix = stripped.split(":", 1)
    identifier_type = {
        "assetGuid": "assetGuid",
        "armamentAssetGuid": "armamentAssetGuid",
        "actionSelectionAssetGuid": "actionSelectionAssetGuid",
        "colliderAssetGuid": "colliderAssetGuid",
    }.get(prefix)
    if identifier_type is None:
        return None
    numeric_value = suffix.strip()
    if not numeric_value.isdigit():
        return None
    return identifier_type, numeric_value


def _catalogue_identifier_query_candidates(identifier: Any) -> list[tuple[str, str]]:
    stripped = str(identifier or "").strip()
    if not stripped:
        return []
    candidates: list[tuple[str, str]] = []

    def add(identifier_type: str, identifier_value: str) -> None:
        key = (identifier_type, identifier_value)
        if key not in candidates:
            candidates.append(key)

    if typed_identifier := _typed_identifier_token(stripped):
        add(*typed_identifier)
    if typed_identifier is None and (asset_guid := _asset_guid_value(stripped)):
        add("assetGuid", asset_guid)
    add("rawIdentifier", stripped)
    return candidates


def _catalogue_asset_guid_rows(
    connection: sqlite3.Connection,
    record_types: tuple[str, ...],
) -> list[sqlite3.Row]:
    placeholders = ", ".join("?" for _ in record_types)
    try:
        return connection.execute(
            f"""
            select c.catalogue_id, c.record_type, c.display_name, c.category_slug, c.raw_identifiers,
                   c.modifier_data, f.identifier_value as asset_guid
            from catalogue_items c
            join catalogue_local_fact f on f.catalogue_id = c.catalogue_id
            where c.record_type in ({placeholders})
              and f.identifier_type = 'assetGuid'
            order by c.display_name
            """,
            record_types,
        ).fetchall()
    except sqlite3.OperationalError:
        return []


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        values = value
    else:
        values = [value]
    return [text for text in (str(item).strip() for item in values) if text]


def _normalize_match_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _is_diagnostic_source_location(source_location: Any) -> bool:
    normalized = str(source_location or "").strip().lower()
    return any(normalized.startswith(prefix) for prefix in DIAGNOSTIC_SOURCE_LOCATION_PREFIXES)


def _diagnostic_source_location_clauses(column_expr: str = "lower(o.source_location)") -> list[str]:
    return [f"{column_expr} not like '{prefix}%'" if not prefix.endswith("%") else f"{column_expr} not like '{prefix}'" for prefix in DIAGNOSTIC_SOURCE_LOCATION_PREFIXES]


def _clamp_quality(value: float) -> float:
    return max(0.0, min(1.0, value))


def _modifier_quality_score(
    modifier: dict[str, Any],
    display_modifier: dict[str, Any],
) -> float | None:
    quality_direction = str(
        modifier.get("qualityDirection")
        or display_modifier.get("qualityDirection")
        or "direct"
    ).strip().lower()
    current_value = _to_float(display_modifier.get("currentValue"))
    minimum = _to_float(display_modifier.get("range", {}).get("min")) if isinstance(display_modifier.get("range"), dict) else None
    maximum = _to_float(display_modifier.get("range", {}).get("max")) if isinstance(display_modifier.get("range"), dict) else None
    has_degenerate_range = minimum is not None and maximum is not None and maximum == minimum
    if (
        current_value is not None
        and minimum is not None
        and maximum is not None
        and not has_degenerate_range
    ):
        favorable = minimum if quality_direction == "inverse" else maximum
        if abs(current_value - favorable) <= 1e-9:
            return 1.0
    quality = _to_float(modifier.get("qualityNormalized"))
    if quality is not None:
        if has_degenerate_range:
            return None
        value = 1.0 - quality if quality_direction == "inverse" else quality
        return _clamp_quality(value)

    if (
        current_value is not None
        and minimum is not None
        and maximum is not None
        and not has_degenerate_range
    ):
        value = (current_value - minimum) / (maximum - minimum)
        if quality_direction == "inverse":
            value = 1.0 - value
        return _clamp_quality(value)
    return None


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped and stripped.lower() != "unknown" and not re.fullmatch(r"-?\d+(?:\.\d+)?", stripped):
            return None
        if not stripped or stripped.lower() == "unknown":
            return None
        return float(stripped)
    return None


def _modifier_ref_keys(value: Any) -> set[str]:
    if not isinstance(value, str) or not value.strip():
        return set()
    return {
        key
        for key in (
            _normalize_match_key(value),
            _normalize_match_key(canonical_modifier_ref(value)),
        )
        if key
    }


def _catalogue_modifier_match_keys(item: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for field in ("catalogue_id", "display_name"):
        keys.update(_modifier_ref_keys(item.get(field)))
    raw_identifiers = item.get("raw_identifiers")
    if isinstance(raw_identifiers, list):
        for identifier in raw_identifiers:
            keys.update(_modifier_ref_keys(identifier))

    modifier_data = item.get("modifier_data")
    if not isinstance(modifier_data, dict):
        return keys
    for field in (
        "enchantmentId",
        "enhancement_id",
        "modifier_id",
        "template_id",
        "template",
        "descriptionId",
        "name",
    ):
        keys.update(_modifier_ref_keys(modifier_data.get(field)))
    linked_refs = modifier_data.get("linkedEnchantmentRefs")
    if isinstance(linked_refs, list):
        for identifier in linked_refs:
            keys.update(_modifier_ref_keys(identifier))
    return keys


def _decode_json_fields(item: dict[str, Any], *fields: tuple[str, Any]) -> dict[str, Any]:
    for key, fallback in fields:
        item[key] = _decode_json_field(item.get(key), fallback)
    return item


def _clean_modifier_display_name(template: Any, fallback: Any) -> str:
    if not isinstance(template, str) or not template.strip():
        return str(fallback or "").strip()
    cleaned = re.sub(
        r"\s+by\s+\{\d+\}\s+(?=(against|for|while|when|after|before|if|is|on|from|to|with|per|every)\b)",
        " ",
        template,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s*\{\d+\}\s*", " ", cleaned)
    cleaned = re.sub(
        r"\s+by\s+(?=(against|for|while|when|after|before|if|is|on|from|to|with|per|every)\b)",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+by\s*$", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or str(fallback or template).strip()


def _modifier_catalogue_metadata(modifier: dict[str, Any]) -> dict[str, Any] | None:
    metadata: dict[str, Any] = {}
    raw_identifiers = modifier.get("raw_identifiers")
    if isinstance(raw_identifiers, list):
        metadata["raw_identifiers"] = [identifier for identifier in raw_identifiers if isinstance(identifier, str)]
    for field in (
        "catalogue_id",
        "template",
        "range",
        "valueKind",
        "polarity",
        "qualityDirection",
        "rangeSource",
        "templateValues",
        "modifierSubtype",
        "facetEffects",
        "linkedEnchantmentRefs",
        "display_name",
    ):
        value = modifier.get(field)
        if value is not None:
            metadata[field] = value
    return metadata or None


def _catalogue_modifier_metadata_from_row(
    catalogue_row: dict[str, Any],
    *,
    fallback_subtype: str | None = None,
) -> dict[str, Any]:
    modifier_data = catalogue_row.get("modifier_data") if isinstance(catalogue_row.get("modifier_data"), dict) else {}
    subtype = _effective_modifier_subtype(catalogue_row) or fallback_subtype
    template_text = str(
        modifier_data.get("template")
        or modifier_data.get("description")
        or catalogue_row.get("display_name")
        or ""
    ).strip()
    fixed_value = modifier_data.get("fixed")
    effective_fixed = (
        bool(fixed_value)
        if isinstance(fixed_value, bool) and fixed_value
        else is_effectively_fixed_modifier(
            subtype or "",
            text=template_text,
            value_kind=str(modifier_data.get("valueKind") or ""),
        )
    )
    return {
        "catalogue_id": catalogue_row.get("catalogue_id"),
        "display_name": catalogue_row.get("display_name"),
        "template": modifier_data.get("template"),
        "range": modifier_data.get("range"),
        "valueKind": modifier_data.get("valueKind"),
        "polarity": modifier_data.get("polarity"),
        "qualityDirection": modifier_data.get("qualityDirection"),
        "templateValues": modifier_data.get("templateValues"),
        "rangeSource": modifier_data.get("rangeSource"),
        "modifierSubtype": subtype,
        "fixed": effective_fixed,
        "facetEffects": modifier_data.get("facetEffects"),
        "linkedEnchantmentRefs": modifier_data.get("linkedEnchantmentRefs"),
    }


def _sync_owned_modifier_with_catalogue_metadata(
    modifier: dict[str, Any],
    catalogue_modifier: dict[str, Any],
) -> dict[str, Any]:
    synced = dict(modifier)
    for field in (
        "catalogue_id",
        "display_name",
        "template",
        "range",
        "valueKind",
        "polarity",
        "qualityDirection",
        "templateValues",
        "modifierSubtype",
        "rangeSource",
        "fixed",
        "facetEffects",
        "linkedEnchantmentRefs",
    ):
        if field not in catalogue_modifier:
            continue
        value = catalogue_modifier.get(field)
        if value is None:
            synced.pop(field, None)
            continue
        synced[field] = value
    return synced


def _normalize_owned_modifier_roll(
    connection: sqlite3.Connection,
    modifier: dict[str, Any],
    *,
    lookup_cache: dict[tuple[str, str | None], dict[str, Any] | None] | None = None,
) -> tuple[dict[str, Any], bool]:
    normalized = dict(modifier)
    subtype = normalized.get("modifierSubtype")
    catalogue_row = None
    catalogue_id = normalized.get("catalogue_id")
    if isinstance(catalogue_id, str) and catalogue_id.strip():
        if lookup_cache is not None:
            catalogue_row = _catalogue_modifier_from_lookup_cache(lookup_cache, catalogue_id.strip(), subtype)
        if catalogue_row is None:
            catalogue_row = _find_catalogue_modifier_by_catalogue_id(
                connection,
                catalogue_id.strip(),
                modifier_type=subtype,
            )
    if catalogue_row is None:
        for ref in _modifier_lookup_refs(normalized):
            if lookup_cache is not None:
                catalogue_row = _catalogue_modifier_from_lookup_cache(lookup_cache, ref, subtype)
            else:
                catalogue_row = find_catalogue_modifier_for_ref(connection, ref, subtype)
            if catalogue_row is not None:
                break
    if catalogue_row is None:
        return normalized, False
    reconciled = _sync_owned_modifier_with_catalogue_metadata(
        normalized,
        _metadata_for_roll(_catalogue_modifier_metadata_from_row(catalogue_row, fallback_subtype=subtype), normalized),
    )
    return reconciled, reconciled != modifier


def _normalize_owned_modifier_rolls(
    connection: sqlite3.Connection,
    modifier_rolls: Any,
    *,
    lookup_cache: dict[tuple[str, str | None], dict[str, Any] | None] | None = None,
) -> tuple[list[Any], bool]:
    if not isinstance(modifier_rolls, list):
        return [], False
    normalized_rolls: list[Any] = []
    changed = False
    for modifier in modifier_rolls:
        if not isinstance(modifier, dict):
            normalized_rolls.append(modifier)
            continue
        normalized_modifier, modifier_changed = _normalize_owned_modifier_roll(
            connection,
            modifier,
            lookup_cache=lookup_cache,
        )
        normalized_rolls.append(normalized_modifier)
        changed = changed or modifier_changed
    return normalized_rolls, changed


def _modifier_lookup_refs(modifier: dict[str, Any]) -> list[str]:
    refs: list[str] = []
    for field in ("enhancement_id", "modifier_id", "template_id", "catalogue_id", "display_name"):
        value = modifier.get(field)
        if isinstance(value, str) and value.strip():
            refs.append(value.strip())
    raw_identifiers = modifier.get("raw_identifiers")
    if isinstance(raw_identifiers, list):
        refs.extend(identifier for identifier in raw_identifiers if isinstance(identifier, str) and identifier.strip())
    linked_refs = modifier.get("linkedEnchantmentRefs")
    if isinstance(linked_refs, list):
        refs.extend(identifier for identifier in linked_refs if isinstance(identifier, str) and identifier.strip())
    return refs


def _find_catalogue_modifier_by_catalogue_id(
    connection: sqlite3.Connection,
    catalogue_id: str,
    *,
    modifier_type: str | None = None,
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        select catalogue_id, record_type, display_name, category_slug, image_path,
               raw_identifiers, modifier_data, source_metadata, extraction_status
        from catalogue_items
        where catalogue_id = ?
        and (
            record_type in ('enhancement', 'modifier', 'rune')
            or (record_type = 'item' and category_slug = 'gems')
        )
        """,
        (catalogue_id,),
    ).fetchone()
    if row is None:
        return None
    item = _decode_json_fields(
        dict(row),
        ("raw_identifiers", []),
        ("modifier_data", {}),
        ("source_metadata", {}),
    )
    item = _with_effective_modifier_metadata(item)
    subtype = _effective_modifier_subtype(item)
    if modifier_type and subtype != modifier_type:
        return None
    return item


def _catalogue_modifier_lookup_cache(
    connection: sqlite3.Connection,
    *,
    include_enchantment_refs: bool = False,
) -> dict[tuple[str, str | None], dict[str, Any] | None]:
    record_types = "'enhancement', 'modifier', 'rune'"
    if include_enchantment_refs:
        record_types += ", 'enchantment-ref'"
    item_rows = connection.execute(
        f"""
        select catalogue_id, record_type, display_name, category_slug, image_path,
               raw_identifiers, modifier_data, source_metadata, extraction_status
        from catalogue_items
        where (
            record_type in ({record_types})
            or (record_type = 'item' and category_slug = 'gems')
        )
        order by display_name
        """
    ).fetchall()
    ranked_cache: dict[tuple[str, str | None], tuple[tuple[Any, ...], dict[str, Any]]] = {}
    items_by_catalogue_id: dict[str, dict[str, Any]] = {}
    for row in item_rows:
        item = _decode_json_fields(
            dict(row),
            ("raw_identifiers", []),
            ("modifier_data", {}),
            ("source_metadata", {}),
        )
        item = _with_effective_modifier_metadata(item)
        items_by_catalogue_id[str(item.get("catalogue_id") or "")] = item

    fact_rows = connection.execute(
        f"""
        select c.catalogue_id, f.identifier_type, f.identifier_value
        from catalogue_local_fact f
        join catalogue_items c on c.catalogue_id = f.catalogue_id
        where (
            c.record_type in ({record_types})
            or (c.record_type = 'item' and c.category_slug = 'gems')
        )
          and f.identifier_type in (
            'linkedEnchantmentRef',
            'rawIdentifier',
            'enchantmentId',
            'descriptionId',
            'localizationId'
          )
        order by c.display_name, c.catalogue_id
        """
    ).fetchall()
    for row in fact_rows:
        item = items_by_catalogue_id.get(str(row["catalogue_id"] or ""))
        if item is None:
            continue
        subtype = _effective_modifier_subtype(item)
        _cache_catalogue_modifier_ref(
            ranked_cache,
            row["identifier_value"],
            subtype,
            item,
            rank=_catalogue_modifier_identifier_rank(row["identifier_type"]),
        )
    for item in items_by_catalogue_id.values():
        subtype = _effective_modifier_subtype(item)
        for ref in _catalogue_modifier_alias_refs(item):
            _cache_catalogue_modifier_ref(ranked_cache, ref, subtype, item, rank=3)
    return {cache_key: cache_item for cache_key, (_, cache_item) in ranked_cache.items()}


def _cache_catalogue_modifier_ref(
    ranked_cache: dict[tuple[str, str | None], tuple[tuple[Any, ...], dict[str, Any]]],
    ref: Any,
    subtype: str | None,
    item: dict[str, Any],
    *,
    rank: int,
) -> None:
    if not isinstance(ref, str) or not ref.strip():
        return
    candidate_rank = _catalogue_modifier_candidate_rank(item, rank)
    for lookup_subtype in {subtype, None}:
        for lookup_key in _modifier_ref_keys(ref):
            cache_key = (lookup_key, lookup_subtype)
            current = ranked_cache.get(cache_key)
            if current is None or candidate_rank < current[0]:
                ranked_cache[cache_key] = (candidate_rank, item)


def _catalogue_modifier_identifier_rank(identifier_type: Any) -> int:
    normalized = str(identifier_type or "").strip()
    return {
        "linkedEnchantmentRef": 0,
        "rawIdentifier": 1,
        "enchantmentId": 2,
        "descriptionId": 2,
        "localizationId": 2,
    }.get(normalized, 3)


def _catalogue_modifier_alias_refs(item: dict[str, Any]) -> list[str]:
    refs: list[str] = []
    for value in (item.get("display_name"), item.get("catalogue_id")):
        if isinstance(value, str) and value.strip():
            refs.append(value.strip())
    modifier_data = item.get("modifier_data") if isinstance(item.get("modifier_data"), dict) else {}
    if not isinstance(modifier_data, dict):
        return refs
    for field in ("template", "name", "enchantmentId", "descriptionId", "localizationId"):
        value = modifier_data.get(field)
        if isinstance(value, str) and value.strip():
            refs.append(value.strip())
    return refs


def _catalogue_modifier_metadata_score(item: dict[str, Any]) -> int:
    modifier_data = item.get("modifier_data") if isinstance(item.get("modifier_data"), dict) else {}
    if not isinstance(modifier_data, dict):
        return 0
    score = 0
    if isinstance(modifier_data.get("template"), str) and modifier_data.get("template").strip():
        score += 1
    if isinstance(modifier_data.get("valueKind"), str) and modifier_data.get("valueKind").strip():
        score += 1
    if isinstance(modifier_data.get("polarity"), str) and modifier_data.get("polarity").strip():
        score += 1
    if isinstance(modifier_data.get("qualityDirection"), str) and modifier_data.get("qualityDirection").strip():
        score += 1
    if _is_modifier_range(modifier_data.get("range")):
        score += 2
    if isinstance(modifier_data.get("rangeSource"), dict) and modifier_data.get("rangeSource"):
        score += 1
    if modifier_data.get("fixed") is not None:
        score += 1
    linked_refs = modifier_data.get("linkedEnchantmentRefs")
    if isinstance(linked_refs, list) and any(isinstance(value, str) and value.strip() for value in linked_refs):
        score += 1
    return score


def _catalogue_modifier_candidate_rank(item: dict[str, Any], base_rank: int) -> tuple[Any, ...]:
    catalogue_id = str(item.get("catalogue_id") or "")
    record_type = str(item.get("record_type") or "").strip().lower()
    subtype_rank = {
        "enchantment": 0,
        "facet": 1,
    }.get(_effective_modifier_subtype(item), 2)
    source_rank = 0 if catalogue_id.startswith("local:") else 1 if catalogue_id.startswith("steam:") else 2
    record_rank = {"enhancement": 0, "modifier": 1, "rune": 2, "item": 3}.get(record_type, 4)
    return (
        base_rank,
        subtype_rank,
        source_rank,
        -_catalogue_modifier_metadata_score(item),
        record_rank,
        str(item.get("display_name") or "").lower(),
        catalogue_id,
    )


def _enrich_owned_modifier(
    connection: sqlite3.Connection,
    modifier: dict[str, Any],
    *,
    modifier_type: str | None = None,
    lookup_cache: dict[tuple[str, str | None], dict[str, Any] | None] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    enriched = dict(modifier)
    subtype = modifier_type or enriched.get("modifierSubtype")
    catalogue_modifier = _modifier_catalogue_metadata(enriched)
    catalogue_row = None
    catalogue_id = enriched.get("catalogue_id")
    if isinstance(catalogue_id, str) and catalogue_id.strip():
        if lookup_cache is not None:
            catalogue_row = _catalogue_modifier_from_lookup_cache(lookup_cache, catalogue_id.strip(), subtype)
        if catalogue_row is None:
            catalogue_row = _find_catalogue_modifier_by_catalogue_id(
                connection,
                catalogue_id.strip(),
                modifier_type=subtype,
            )
    if catalogue_row is None:
        for ref in _modifier_lookup_refs(enriched):
            cache_hit = False
            if lookup_cache is not None:
                cache_hit, catalogue_row = _catalogue_modifier_cache_lookup(lookup_cache, ref, subtype)
            if not cache_hit:
                catalogue_row = find_catalogue_modifier_for_ref(
                    connection,
                    ref,
                    modifier_type=subtype,
                    lookup_cache=lookup_cache,
                )
                if lookup_cache is not None:
                    for lookup_key in _modifier_ref_keys(ref):
                        lookup_cache[(lookup_key, subtype)] = catalogue_row
            if not catalogue_row:
                continue
            break
    if catalogue_row is not None:
        catalogue_modifier = {
            **(catalogue_modifier or {}),
            **_metadata_for_roll(
                _catalogue_modifier_metadata_from_row(catalogue_row, fallback_subtype=subtype), enriched
            ),
        }
    if isinstance(catalogue_modifier, dict) and not _is_modifier_range(catalogue_modifier.get("range")):
        linked_lookup_modifier = {**catalogue_modifier, **enriched}
        for ref in _modifier_lookup_refs(linked_lookup_modifier):
            linked_row = None
            cache_hit = False
            if lookup_cache is not None:
                cache_hit, linked_row = _catalogue_modifier_cache_lookup(lookup_cache, ref, subtype)
            if not cache_hit:
                linked_row = find_catalogue_modifier_for_ref(
                    connection,
                    ref,
                    modifier_type=subtype,
                    lookup_cache=lookup_cache,
                )
                if lookup_cache is not None:
                    for lookup_key in _modifier_ref_keys(ref):
                        lookup_cache[(lookup_key, subtype)] = linked_row
            if linked_row is None:
                continue
            if linked_row.get("catalogue_id") == catalogue_modifier.get("catalogue_id"):
                continue
            linked_modifier = _metadata_for_roll(
                _catalogue_modifier_metadata_from_row(linked_row, fallback_subtype=subtype), enriched
            )
            if not _is_modifier_range(linked_modifier.get("range")):
                continue
            catalogue_modifier = {
                **catalogue_modifier,
                **{key: value for key, value in linked_modifier.items() if value is not None},
            }
            break
    if isinstance(catalogue_modifier, dict):
        enriched = _sync_owned_modifier_with_catalogue_metadata(enriched, catalogue_modifier)
    if modifier_type and enriched.get("modifierSubtype") is None:
        enriched["modifierSubtype"] = modifier_type
    return enriched, catalogue_modifier


def _build_owned_display(
    connection: sqlite3.Connection,
    item: dict[str, Any],
    *,
    lookup_cache: dict[tuple[str, str | None], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    enriched_modifiers: list[dict[str, Any]] = []
    source_modifiers = item.get("modifier_rolls", []) if isinstance(item.get("modifier_rolls"), list) else []
    for modifier in source_modifiers:
        if not isinstance(modifier, dict):
            continue
        enriched_modifier, _ = _enrich_owned_modifier(
            connection,
            modifier,
            lookup_cache=lookup_cache,
        )
        enriched_modifiers.append(enriched_modifier)
    return build_owned_item_display({**item, "modifier_rolls": enriched_modifiers})


def find_catalogue_modifier_for_ref(
    connection: sqlite3.Connection,
    modifier_ref: str,
    modifier_type: str | None = None,
    lookup_cache: dict[tuple[str, str | None], dict[str, Any] | None] | None = None,
) -> dict[str, Any] | None:
    requested_ref = str(modifier_ref or "").strip()

    lookup_cache = lookup_cache or _catalogue_modifier_lookup_cache(connection)
    cached = _catalogue_modifier_from_lookup_cache(lookup_cache, requested_ref, modifier_type)
    if cached is not None:
        return cached

    normalized_targets = _modifier_ref_keys(requested_ref)
    if not normalized_targets:
        return None

    rows = connection.execute(
        """
        select catalogue_id, record_type, display_name, category_slug, image_path,
               raw_identifiers, modifier_data, source_metadata, extraction_status
        from catalogue_items
        where (
            record_type in ('enhancement', 'modifier', 'rune')
            or (record_type = 'item' and category_slug = 'gems')
        )
        order by display_name
        """
    ).fetchall()

    best_match: tuple[tuple[Any, ...], dict[str, Any]] | None = None
    for row in rows:
        item = dict(row)
        item = _decode_json_fields(
            item,
            ("raw_identifiers", []),
            ("modifier_data", {}),
            ("source_metadata", {}),
        )
        item = _with_effective_modifier_metadata(item)
        subtype = _effective_modifier_subtype(item)
        if modifier_type and subtype != modifier_type:
            continue
        modifier_data = item.get("modifier_data")
        linked_refs = modifier_data.get("linkedEnchantmentRefs", []) if isinstance(modifier_data, dict) else []
        raw_identifiers = item.get("raw_identifiers", [])
        match_rank: int | None = None
        if normalized_targets & {key for value in linked_refs if isinstance(value, str) for key in _modifier_ref_keys(value)}:
            match_rank = 0
        elif normalized_targets & {key for value in raw_identifiers if isinstance(value, str) for key in _modifier_ref_keys(value)}:
            match_rank = 1
        elif normalized_targets & _catalogue_modifier_match_keys(item):
            match_rank = 2
        if match_rank is None:
            continue
        candidate = (_catalogue_modifier_candidate_rank(item, match_rank), item)
        if best_match is None or candidate[0] < best_match[0]:
            best_match = candidate

    return best_match[1] if best_match else None


def _catalogue_modifier_from_lookup_cache(
    lookup_cache: dict[tuple[str, str | None], dict[str, Any] | None],
    modifier_ref: Any,
    modifier_type: str | None = None,
) -> dict[str, Any] | None:
    requested_ref = str(modifier_ref or "").strip()
    normalized_targets = _modifier_ref_keys(requested_ref)
    if not normalized_targets:
        return None
    for target in sorted(normalized_targets):
        cache_key = (target, modifier_type) if modifier_type else (target, None)
        cached = lookup_cache.get(cache_key)
        if cached is not None:
            return cached
    return None


def _catalogue_modifier_cache_lookup(
    lookup_cache: dict[tuple[str, str | None], dict[str, Any] | None],
    modifier_ref: Any,
    modifier_type: str | None = None,
) -> tuple[bool, dict[str, Any] | None]:
    requested_ref = str(modifier_ref or "").strip()
    normalized_targets = _modifier_ref_keys(requested_ref)
    if not normalized_targets:
        return False, None
    for target in sorted(normalized_targets):
        exact_key = (target, modifier_type) if modifier_type else (target, None)
        if exact_key in lookup_cache:
            return True, lookup_cache[exact_key]
        generic_key = (target, None)
        if modifier_type and generic_key in lookup_cache:
            return True, lookup_cache[generic_key]
    return False, None


def _bridge_modifier_asset_guid(candidate: dict[str, Any]) -> str | None:
    asset_guid = candidate.get("asset_guid")
    if asset_guid not in (None, ""):
        text = str(asset_guid).strip()
        return text or None
    raw_identifiers = candidate.get("raw_identifiers")
    if not isinstance(raw_identifiers, list):
        return None
    for identifier in raw_identifiers:
        if not isinstance(identifier, str) or not identifier.startswith("assetGuid:"):
            continue
        text = identifier.split(":", 1)[1].strip()
        if text:
            return text
    return None


def _bridge_modifier_display_text(value: Any) -> str | None:
    text = str(value or "")
    text = re.sub(r"<[^>]+>|\[/?!?s?[A-Za-z]*\]|\[[A-Za-z0-9]+\]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def _bridge_modifier_effect_ref(candidate: dict[str, Any]) -> str | None:
    linked_refs = candidate.get("linkedEnchantmentRefs")
    if isinstance(linked_refs, list):
        for value in linked_refs:
            text = str(value or "").strip()
            if text:
                return text
    modifier_data = candidate.get("modifier_data")
    if isinstance(modifier_data, dict):
        linked_refs = modifier_data.get("linkedEnchantmentRefs")
        if isinstance(linked_refs, list):
            for value in linked_refs:
                text = str(value or "").strip()
                if text:
                    return text
        text = str(modifier_data.get("enchantmentId") or "").strip()
        if text:
            return text
    text = str(candidate.get("enchantment_id") or "").strip()
    return text or None


def _bridge_modifier_description_id(candidate: dict[str, Any]) -> str | None:
    text = str(candidate.get("descriptionId") or "").strip()
    if text:
        return text
    modifier_data = candidate.get("modifier_data")
    if not isinstance(modifier_data, dict):
        return None
    text = str(modifier_data.get("descriptionId") or "").strip()
    return text or None


def _effective_modifier_subtype(item: dict[str, Any]) -> str | None:
    modifier_data = item.get("modifier_data")
    if isinstance(modifier_data, dict):
        subtype = modifier_data.get("modifierSubtype")
        if isinstance(subtype, str) and subtype:
            return subtype
        description_id = modifier_data.get("descriptionId")
        if isinstance(description_id, str) and (
            description_id.startswith("keywords.facets.") or description_id.startswith("traits.")
        ):
            return "facet"

    record_type = str(item.get("record_type") or "").lower()
    category_slug = str(item.get("category_slug") or "").lower()
    if record_type == "rune" or (record_type == "item" and category_slug == "runes"):
        return "equipment-rune"
    if category_slug == "enchantments" and record_type in {"enhancement", "modifier"}:
        return "enchantment"
    if category_slug == "facets" and record_type in {"enhancement", "modifier"}:
        return "facet"
    if category_slug == "gems" and record_type == "item":
        return "gem"
    return None


def _with_effective_modifier_metadata(item: dict[str, Any]) -> dict[str, Any]:
    modifier_data = item.get("modifier_data")
    if not isinstance(modifier_data, dict):
        return item
    subtype = _effective_modifier_subtype(item)
    if not subtype:
        return item
    normalized_data = dict(modifier_data)
    normalized_data["modifierSubtype"] = subtype
    template_text = str(
        normalized_data.get("template")
        or normalized_data.get("description")
        or item.get("display_name")
        or ""
    ).strip()
    normalized_data["fixed"] = (
        bool(normalized_data.get("fixed"))
        if isinstance(normalized_data.get("fixed"), bool) and normalized_data.get("fixed")
        else is_effectively_fixed_modifier(
            subtype,
            text=template_text,
            value_kind=str(normalized_data.get("valueKind") or ""),
        )
    )
    item["modifier_data"] = normalized_data
    if subtype == "facet":
        item["category_slug"] = "facets"
    return item


def _is_modifier_range(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    return all(isinstance(value.get(key), (int, float)) and not isinstance(value.get(key), bool) for key in ("min", "max"))


def clear_game_catalogue_snapshot(connection: sqlite3.Connection) -> None:
    connection.execute("update owned_items set catalogue_id = null")
    connection.execute("delete from catalogue_items where record_type != 'category'")
    connection.commit()


def replace_merchant_sources(
    connection: sqlite3.Connection,
    activity_names: dict[int, str],
    trade_costs: dict[int, list[list[int]]],
    first_talks: dict[int, list[list[int]]],
) -> None:
    connection.execute("delete from merchant_activities")
    connection.execute("delete from merchant_trade_costs")
    connection.execute("delete from merchant_first_talks")
    connection.executemany(
        "insert into merchant_activities (guid, name) values (?, ?)",
        [(str(guid), name) for guid, name in activity_names.items()],
    )
    connection.executemany(
        "insert into merchant_trade_costs (guid, cost) values (?, ?)",
        [(str(guid), json.dumps(cost)) for guid, cost in trade_costs.items()],
    )
    connection.executemany(
        "insert into merchant_first_talks (guid, talks) values (?, ?)",
        [(str(guid), json.dumps(talks)) for guid, talks in first_talks.items()],
    )
    connection.commit()


def replace_character_classes(
    connection: sqlite3.Connection, class_names: dict[int, str], character_classes: dict[int, dict[str, Any]]
) -> None:
    connection.execute("delete from character_classes")
    connection.executemany(
        "insert into character_classes (number, name, traits, runes) values (?, ?, ?, ?)",
        [
            (
                found["number"],
                class_names[guid],
                json.dumps([[trait, cost, class_names.get(trait, "")] for trait, cost in found["traits"]]),
                json.dumps([[rune, cost, ""] for rune, cost in found["runes"]]),
            )
            for guid, found in character_classes.items()
            if guid in class_names
        ],
    )
    connection.commit()


def replace_class_progress(connection: sqlite3.Connection, progress: list[dict[str, Any]]) -> None:
    connection.execute("delete from class_progress")
    connection.executemany(
        "insert into class_progress (number, points, earned, unlocked) values (:number, :points, :earned, :unlocked)",
        [{**entry, "unlocked": json.dumps(entry["unlocked"])} for entry in progress],
    )


def merchant_sources(
    connection: sqlite3.Connection,
) -> tuple[dict[int, str], dict[int, list[list[int]]], dict[int, list[list[int]]]]:
    return (
        {int(row["guid"]): row["name"] for row in connection.execute("select guid, name from merchant_activities")},
        {
            int(row["guid"]): json.loads(row["cost"])
            for row in connection.execute("select guid, cost from merchant_trade_costs")
        },
        {
            int(row["guid"]): json.loads(row["talks"])
            for row in connection.execute("select guid, talks from merchant_first_talks")
        },
    )


def record_game_build(connection: sqlite3.Connection, subject: str, build: int | None) -> None:
    connection.execute(
        """
        insert into game_build_stamps (subject, build) values (?, ?)
        on conflict(subject) do update set build = excluded.build
        """,
        (subject, build),
    )
    connection.commit()


def is_option_on(connection: sqlite3.Connection, name: str, starts_on: bool = True) -> bool:
    row = connection.execute("select is_on from options where name = ?", (name,)).fetchone()
    return starts_on if row is None else bool(row["is_on"])


def set_option(connection: sqlite3.Connection, name: str, is_on: bool) -> None:
    connection.execute("insert or replace into options (name, is_on) values (?, ?)", (name, is_on))
    connection.commit()


def recorded_game_build(connection: sqlite3.Connection, subject: str) -> int | None:
    row = connection.execute("select build from game_build_stamps where subject = ?", (subject,)).fetchone()
    return row["build"] if row else None
