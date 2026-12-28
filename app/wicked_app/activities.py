from __future__ import annotations

import re
import sqlite3


AREAS = {
    "namelessPass": "Nameless Pass",
    "orbanGlades": "Orban Glades",
    "blackTrench": "Black Trench",
    "shallows": "The Shallows",
    "lowlandMeadows": "Lowland Meadows",
    "marinersKeep": "Mariner's Keep",
    "marinWoods": "Marin Woods",
}
GOAL = re.compile(r"<color=#f2e6bd>(.*?)</color>", re.DOTALL)
NOT_KNOWN: dict[str, str | None] = {"area": None, "goal": None, "picture": None}


def area_of(internal_name: str) -> str | None:
    """The game shows the area on its map only, but the internal name starts with it."""
    place = internal_name.removeprefix("patrol").lower()
    return next((area for start, area in AREAS.items() if place.startswith(start.lower())), None)


def goal_of(description: str) -> str | None:
    found = GOAL.search(description)
    return found[1].strip() if found else None


def replace_activities(connection: sqlite3.Connection, activities: dict[int, dict[str, str | None]]) -> None:
    connection.execute("delete from activities")
    connection.executemany(
        "insert into activities (guid, name, area, goal, picture) values (:guid, :name, :area, :goal, :picture)",
        [{"guid": str(guid), **activity} for guid, activity in activities.items()],
    )
    connection.commit()


def known_activities(connection: sqlite3.Connection) -> dict[str, dict[str, str | None]]:
    rows = connection.execute("select guid, name, area, goal, picture from activities")
    return {row["guid"]: {field: row[field] for field in ("name", *NOT_KNOWN)} for row in rows}


def rewarding_activity(
    guid: str, kind: str | None, activities: dict[str, dict[str, str | None]]
) -> dict[str, str | None] | None:
    if kind is None:
        return None
    return {"id": guid, "kind": kind, **activities.get(guid, {"name": kind.capitalize(), **NOT_KNOWN})}
