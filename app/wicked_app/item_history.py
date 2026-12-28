from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .database import owned_source_kind
from .game_build import save_file_identity
from .merchants import VENDOR_BUYBACK


OWNED_KINDS = ("character", "realm")


def item_key(source_kind: str, raw_fields: dict[str, Any]) -> str | None:
    """The game gives every item its own seed. The key changes when a shop item becomes yours."""
    if source_kind == "unknown" or not raw_fields.get("seed"):
        return None
    owner = "own" if source_kind in (*OWNED_KINDS, VENDOR_BUYBACK) else "shop"
    return f"{owner}:{raw_fields.get('asset_guid')}:{raw_fields['seed']}"


def record_item_history(connection: sqlite3.Connection, saves: list[Path], saved_at: float) -> None:
    """Remember when each item was first seen. The first list of a character has no new items."""
    scope = "|".join(sorted((save_file_identity(path) or ("", path.stem))[1] for path in saves))
    known = {
        row["item_key"]: (row["quantity"], row["first_seen"])
        for row in connection.execute("select item_key, quantity, first_seen from item_history where scope = ?", (scope,))
    }
    quantities: dict[str, int] = {}
    for row in connection.execute("select source_file_copy, raw_fields, quantity from owned_items"):
        raw_fields = json.loads(row["raw_fields"])
        if key := item_key(owned_source_kind(row["source_file_copy"], raw_fields), raw_fields):
            quantities[key] = quantities.get(key, 0) + (row["quantity"] or 1)

    def first_seen(key: str, quantity: int) -> float | None:
        if not known:
            return None
        old_quantity, old_time = known.get(key, (0, None))
        return saved_at if quantity > old_quantity else old_time

    connection.execute("delete from item_history")
    connection.executemany(
        "insert into item_history (scope, item_key, quantity, first_seen) values (?, ?, ?, ?)",
        [(scope, key, quantity, first_seen(key, quantity)) for key, quantity in quantities.items()],
    )


def first_seen_times(connection: sqlite3.Connection) -> dict[str, float]:
    return dict(connection.execute("select item_key, first_seen from item_history where first_seen is not null").fetchall())
