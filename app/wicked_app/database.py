from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .game_rules import asset_guid
from .merchants import MERCHANT_STORAGE_KINDS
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

        create index if not exists idx_owned_items_catalogue_id
        on owned_items(catalogue_id);

        create index if not exists idx_catalogue_items_record_category_name
        on catalogue_items(record_type, category_slug, display_name);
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
    connection.commit()
    if _has_table(connection, "catalogue_local_fact"):
        _remove_leftovers_of_version_1(connection)


def _has_table(connection: sqlite3.Connection, name: str) -> bool:
    return connection.execute("select 1 from sqlite_master where type = 'table' and name = ?", (name,)).fetchone() is not None


def _remove_leftovers_of_version_1(connection: sqlite3.Connection) -> None:
    connection.execute("delete from owned_items where source_location like '%byte:%'")  # guesses, not items of the save
    connection.execute("drop table if exists catalogue_enchantment_modifier_bridge")
    connection.execute("drop table catalogue_local_fact")
    connection.commit()
    connection.execute("vacuum")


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
    connection.commit()


def upsert_owned_item(
    connection: sqlite3.Connection,
    item: dict[str, Any],
    *,
    commit: bool = True,
) -> None:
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


def catalogue_item_asset_guid_index(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        select catalogue_id, display_name, raw_identifiers, modifier_data
        from catalogue_items
        where record_type = 'item'
        order by display_name
        """
    )
    return [
        {
            "catalogue_id": row["catalogue_id"],
            "display_name": row["display_name"],
            "asset_guid": guid,
            "two_handed": bool(json.loads(row["modifier_data"]).get("twoHanded")),
        }
        for row in rows
        if (guid := asset_guid(json.loads(row["raw_identifiers"]))) is not None
    ]


def catalogue_enchantment_asset_guid_index(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """A save names an enchantment by its id. The text is the one that the game links to that id."""
    enchantments = []
    for row in connection.execute(
        "select display_name, raw_identifiers, modifier_data from catalogue_items where record_type = 'enchantment-ref'"
    ):
        raw_identifiers = json.loads(row["raw_identifiers"])
        modifier_data = json.loads(row["modifier_data"])
        text = modifier_data.get("effectText")
        value_fields = ("range", "valueKind", "qualityDirection", "valueCurve", "doublesOnTwoHanded")
        enchantments.append(
            {
                "display_name": text or row["display_name"],
                "template": text,
                "asset_guid": asset_guid(raw_identifiers),
                "raw_identifiers": raw_identifiers,
                **{field: modifier_data.get(field) for field in value_fields},
            }
        )
    return enchantments


def search_owned_items(
    connection: sqlite3.Connection,
    query: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    pattern = _search_like_pattern(query)
    safe_limit = _bounded_search_limit(limit)
    rows = connection.execute(
        """
        select o.owned_id, o.import_run_id, o.source_file_copy, o.source_location,
               o.raw_identifiers, o.raw_fields, o.catalogue_id, o.quantity, o.modifier_rolls,
               o.parser_confidence, o.notes,
               c.display_name as catalogue_display_name,
               c.category_slug as catalogue_category_slug,
               c.subcategory as catalogue_subcategory,
               c.image_path as catalogue_image_path
        from owned_items o
        left join catalogue_items c on c.catalogue_id = o.catalogue_id
        where lower(o.search_text) like ?
           or lower(c.search_text) like ?
           or lower(c.catalogue_id) like ?
           or lower(c.display_name) like ?
           or lower(c.raw_identifiers) like ?
           or lower(o.modifier_rolls) like ?
        order by
            case when o.catalogue_id is null then 1 else 0 end,
            c.display_name collate nocase,
            o.source_location collate nocase
        limit ?
        """,
        (pattern, pattern, pattern, pattern, pattern, pattern, safe_limit),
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
    for item in items:
        item["source_kind"] = _owned_source_kind(item.get("source_file_copy"), item.get("raw_fields"))
        item["display"] = build_owned_item_display(item)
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


def _decode_json_field(value: Any, fallback: Any) -> Any:
    if isinstance(value, (list, dict)):
        return value
    if not isinstance(value, str):
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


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
