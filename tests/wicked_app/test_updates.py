import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.wicked_app import api
from app.wicked_app.api import create_app
from app.wicked_app.database import connect_database, initialize_database, upsert_owned_item
from app.wicked_app.item_history import first_seen_times, record_item_history
from app.wicked_app.settings import AppSettings
from app.wicked_app.updates import Updates

SAVE = "Character_aaaaaaaa-0000-4000-8000-000000000003.cerimal"


class _Follower:
    def __init__(self, saves: list[Path], outdated: list[object | None] | None = None):
        self.outdated = outdated or [None]
        self.reads: list[str] = []
        self.fails = False
        self.updates = Updates(
            outdated_game=lambda: self.outdated[0],
            newest_saves=lambda: saves,
            read_game=lambda: self._read("game"),
            read_saves=lambda files: self._read(files[0].read_text()),
        )

    def _read(self, what: str) -> None:
        self.reads.append(what)
        if self.fails:
            raise ValueError("half a file")

    def look(self, times: int = 1) -> None:
        for _ in range(times):
            self.updates.step()


def _write(path: Path, text: str, modified: int) -> None:
    path.write_text(text)
    os.utime(path, (modified, modified))


def test_a_save_is_read_once_after_the_game_finished_writing(tmp_path):
    save = tmp_path / SAVE
    _write(save, "first", 100)
    follower = _Follower([save])

    follower.look(1)
    assert follower.reads == []
    _write(save, "second", 120)
    follower.look(1)
    assert follower.reads == []
    follower.look(3)

    assert follower.reads == ["second"]
    assert follower.updates.version == 1


def test_a_failed_save_keeps_the_version_and_is_tried_again_after_the_next_save(tmp_path):
    save = tmp_path / SAVE
    _write(save, "bad", 100)
    follower = _Follower([save])
    follower.fails = True
    follower.look(4)

    assert follower.reads == ["bad"]
    assert follower.updates.version == 0
    assert "half a file" in follower.updates.error

    follower.fails = False
    _write(save, "good", 120)
    follower.look(2)

    assert follower.reads == ["bad", "good"]
    assert (follower.updates.version, follower.updates.error, follower.updates.task) == (1, "", "")


def test_a_new_game_build_is_read_first_and_not_again_after_a_failure(tmp_path):
    save = tmp_path / SAVE
    _write(save, "save", 100)
    follower = _Follower([save], [("37081", 1.0)])
    follower.fails = True
    follower.look(3)

    assert follower.reads == ["game", "save"]

    follower.outdated[0] = ("37081", 2.0)
    follower.look(1)
    assert follower.reads == ["game", "save", "game"]


def test_chosen_saves_are_followed_until_the_newest_are_chosen_again(tmp_path):
    newest, chosen = tmp_path / "newest", tmp_path / "chosen"
    _write(newest, "newest", 100)
    _write(chosen, "chosen", 50)
    follower = _Follower([newest])

    follower.updates.follow([chosen])
    follower.look(2)
    follower.updates.follow([])
    follower.look(2)
    follower.updates.follow(None)
    follower.look(2)

    assert follower.reads == ["chosen", "newest"]


def test_an_update_shows_nothing_until_it_is_complete(tmp_path):
    path = tmp_path / "wicked.sqlite3"
    pages, writer = connect_database(path), connect_database(path)
    initialize_database(pages)
    count = "select count(*) from game_build_stamps"

    with writer.all_or_nothing():
        writer.execute("insert into game_build_stamps values ('one', 1)")
        writer.commit()
        assert pages.execute(count).fetchone()[0] == 0
    assert pages.execute(count).fetchone()[0] == 1

    with pytest.raises(ValueError), writer.all_or_nothing():
        writer.execute("delete from game_build_stamps")
        writer.commit()
        raise ValueError
    assert pages.execute(count).fetchone()[0] == 1


def test_a_failed_import_keeps_the_items(tmp_path, monkeypatch):
    saves = tmp_path / "saves" / "DataStore" / "200"
    saves.mkdir(parents=True)
    (saves / SAVE).write_bytes(b"\0")
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data", save_root=tmp_path / "saves")), raise_server_exceptions=False)
    _own(client.app.state.database, "Inventory[0]", 1, 1)

    def broken_import(connection, *_args, **_kwargs):
        connection.execute("delete from owned_items")
        connection.commit()
        raise ValueError("half a file")

    monkeypatch.setattr(api, "import_save_files", broken_import)

    assert client.post("/api/imports/auto").status_code == 500
    assert client.app.state.database.execute("select count(*) from owned_items").fetchone()[0] == 1
    assert client.get("/api/updates").json() == {"version": 0, "task": "", "progress": "", "error": "", "following": False}


def _own(connection, item_path: str, seed: int, quantity: int, guid: int = 7) -> None:
    upsert_owned_item(
        connection,
        {
            "owned_id": f"{item_path}:{seed}",
            "import_run_id": "run",
            "source_file_copy": SAVE,
            "source_location": item_path,
            "raw_identifiers": [f"assetGuid:{guid}"],
            "raw_fields": {"asset_guid": guid, "seed": seed, "itemPath": item_path},
            "catalogue_id": None,
            "quantity": quantity,
            "modifier_rolls": [],
            "parser_confidence": 1,
            "notes": "",
        },
    )


def test_only_later_items_and_bigger_stacks_are_new(tmp_path):
    connection = connect_database(tmp_path / "wicked.sqlite3")
    initialize_database(connection)

    def save(saved_at: float, *items: tuple[str, int, int], name: str = SAVE) -> dict[str, float]:
        connection.execute("delete from owned_items")
        for item in items:
            _own(connection, *item)
        record_item_history(connection, [Path(name)], saved_at)
        return first_seen_times(connection)

    assert save(100, ("Inventory[0]", 1, 5), ("Inventory[1]", 2, 1)) == {}
    assert save(120, ("Inventory[3]", 1, 5), ("Inventory[0]", 3, 1)) == {"own:7:3": 120}
    assert save(140, ("Inventory[3]", 1, 8), ("Inventory[0]", 3, 1)) == {"own:7:1": 140, "own:7:3": 120}
    assert save(160, ("Inventory[3]", 1, 2), ("Inventory[0]", 3, 1)) == {"own:7:1": 140, "own:7:3": 120}
    assert save(180, ("Inventory[3]", 9, 2), name="Character_other.cerimal") == {}
