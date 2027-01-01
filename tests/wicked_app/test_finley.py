import pytest

from app.wicked_app import save_import
from app.wicked_app.database import connect_database, initialize_database, known_value
from app.wicked_app.finley import FINLEY_PLACE, PLACES, finley_place


RIVER, DAM, *_others = PLACES


@pytest.mark.parametrize(
    ("statuses", "text"),
    [
        ({RIVER: 2, DAM: 0}, "Last save: Finley is in Marin Woods, at the river west of the Sacrament bridge."),
        ({RIVER: 0, DAM: 2}, "Last save: Finley is in Orban Glades."),
        ({RIVER: 2, DAM: 2}, ""),
        ({RIVER: 1}, ""),
        ({}, ""),
    ],
    ids=["river", "dam", "two places", "other status", "nothing"],
)
def test_the_place_is_there_only_when_it_is_clear(statuses, text):
    assert finley_place(statuses) == text


def test_a_new_save_replaces_the_place(tmp_path, monkeypatch):
    connection = connect_database(tmp_path / "test.sqlite3")
    initialize_database(connection)
    statuses = {RIVER: 2}
    monkeypatch.setattr(save_import, "parse_cerimal_documents", lambda content: ["document"])
    monkeypatch.setattr(save_import, "realm_contents", lambda *args: {})
    monkeypatch.setattr(save_import, "realm_progress_from_cerimal_document", lambda *args: (statuses, {}))
    monkeypatch.setattr(save_import, "inventory_snapshots_from_cerimal_document", lambda *args: [])
    monkeypatch.setattr(save_import, "_installed_cerimal_dictionary", lambda *args: None)
    monkeypatch.setattr(save_import, "save_build_number", lambda path: None)
    monkeypatch.setattr(save_import, "_character_progress", lambda *args: ([], None))
    source = tmp_path / "Realm_A.cerimal"
    source.write_bytes(b"save")

    save_import.import_save_files(connection, tmp_path / "imports", [source])
    assert "Marin Woods" in known_value(connection, FINLEY_PLACE)
    statuses[RIVER] = 0
    save_import.import_save_files(connection, tmp_path / "imports", [source])
    assert known_value(connection, FINLEY_PLACE) == ""
