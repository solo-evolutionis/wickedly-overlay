from __future__ import annotations

import json

import pytest
import zstandard as zstd
from fastapi.testclient import TestClient

from app.wicked_app import api
from app.wicked_app.api import create_app
from app.wicked_app.game_build import (
    detect_save_build,
    find_bundles,
    find_save_dictionary,
    installed_build_number,
    list_save_builds,
    save_file_identity,
)
from app.wicked_app.save_scan import list_save_candidates, select_latest_save_files
from app.wicked_app.settings import AppSettings
from app.wicked_app.unity_catalogue import UnityCatalogueResult
from tests.wicked_app.test_cerimal import _doc, _realm_inventory_schema


STEAM_ID = "76561190000000000"
GUID = "aaaaaaaa-0000-4000-8000-000000000003"


def _write(path, data=b"save"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _install(tmp_path, build=300, metadata=b""):
    game = tmp_path / "game"
    data = game / "NoRestForTheWicked_Data"
    _write(data / "StreamingAssets" / "build_version.json", json.dumps({"BuildID": build}).encode())
    _write(data / "il2cpp_data" / "Metadata" / "global-metadata.dat", metadata)
    return game


def _saves(tmp_path):
    root = tmp_path / "NoRestForTheWicked"
    old = root / "DataStore" / "200"
    current = root / "SavesPTR202611" / STEAM_ID / "300"
    _write(old / f"{STEAM_ID}_Character_{GUID}.cerimal")
    _write(current / f"Character_{GUID}.cerimal")
    _write(current / f"Character_{GUID}.cerimal.bak1")
    _write(current / "AccountSettings.cerimal")
    _write(root / "SavesPTR202611" / STEAM_ID / "400" / "AccountSettings.cerimal")
    return root, old, current


def test_installed_build_number_is_unknown_without_a_version_file(tmp_path):
    assert installed_build_number(_install(tmp_path)) == 300
    assert installed_build_number(tmp_path / "missing") is None


def test_save_builds_are_found_in_both_layouts_without_steam_id_folders(tmp_path):
    root, old, current = _saves(tmp_path)

    assert list_save_builds(root) == [current.with_name("400"), current, old]
    assert list_save_builds(root / "DataStore") == [old]


@pytest.mark.parametrize(("installed", "expected"), [(200, "200"), (300, "300"), (999, "300"), (None, "300")])
def test_detect_save_build_prefers_installed_build_then_newest_with_saves(tmp_path, installed, expected):
    root, _, _ = _saves(tmp_path)

    assert detect_save_build(root, installed).name == expected


def test_new_save_file_names_are_read_without_backups_or_settings(tmp_path):
    _, _, current = _saves(tmp_path)

    [candidate] = list_save_candidates(current)

    assert candidate.kind == "character"
    assert candidate.short_id == "0003"
    assert select_latest_save_files(current).character == current / f"Character_{GUID}.cerimal"
    assert save_file_identity(current / "AccountSettings.cerimal") is None


def test_find_save_dictionary_uses_the_requested_id(tmp_path):
    wanted = b"\x37\xa4\x30\xec" + (22).to_bytes(4, "little") + b"wanted"
    other = b"\x37\xa4\x30\xec" + (11).to_bytes(4, "little") + b"other"
    game = _install(tmp_path, metadata=b"text" + other + wanted)

    assert find_save_dictionary(game, 22) == wanted
    assert find_save_dictionary(game, 33) is None
    assert find_save_dictionary(tmp_path / "missing", 22) is None


def test_auto_import_decodes_new_layout_with_dictionary_from_the_game(tmp_path, monkeypatch):
    monkeypatch.delenv("WICKED_CERIMAL_ZSTD_DICT", raising=False)
    samples = [f"item {number} level {number * 7} rarity {number % 4}".encode() * 4 for number in range(2000)]
    dictionary = zstd.train_dictionary(112_640, samples)
    compressed = zstd.ZstdCompressor(dict_data=dictionary).compress(b"\x00\x02\x02\x00")
    root = tmp_path / "saves"
    realm = root / "SavesPTR202611" / STEAM_ID / "300" / f"Realm_{GUID}.cerimal"
    _write(realm, _doc(_realm_inventory_schema(), b"", compressed, compression=1))
    game = _install(tmp_path, metadata=b"text" + dictionary.as_bytes().ljust(112_640, b"\x00") + b"text")
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data", game_install=game, save_root=root)))

    payload = client.post("/api/imports/auto").json()

    assert payload["decoder"]["cerimalDictionaryLoaded"] is True
    assert payload["warnings"] == []
    assert client.get("/api/status").json()["gameBuild"] == 300


def _bundle(tmp_path, name="qdb_assets_all_abc.bundle"):
    return _write(
        tmp_path / "game" / "NoRestForTheWicked_Data" / "StreamingAssets" / "aa" / "StandaloneWindows64" / name
    )


def _unity_item(name):
    return {
        "catalogue_id": f"local:item:{name}",
        "record_type": "item",
        "display_name": name,
        "category_slug": "armor",
        "raw_identifiers": [name],
        "extraction_status": "unity-qdb",
    }


def test_find_bundles_ignores_the_changing_hash(tmp_path):
    qdb = _bundle(tmp_path)
    _bundle(tmp_path, "qdb_binary_assets_all_def.bundle")
    scripts = _bundle(tmp_path, "96f9_monoscripts_123.bundle")

    assert find_bundles(qdb.parent) == {"qdb": qdb, "monoscripts": scripts}


def test_failed_catalogue_build_keeps_the_previous_catalogue(tmp_path, monkeypatch):
    game = _install(tmp_path)
    _bundle(tmp_path)
    results = [
        UnityCatalogueResult(items=(_unity_item("Helm"),), gaps=()),
        UnityCatalogueResult(items=(), gaps=("bundle not readable",)),
    ]
    monkeypatch.setattr(api, "extract_unity_qdb_catalogue", lambda *args, **kwargs: results.pop(0))
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data", game_install=game)))

    first = client.post("/api/updates/game")
    second = client.post("/api/updates/game")

    assert first.status_code == 200
    assert second.status_code == 409
    assert "bundle not readable" in second.json()["detail"]
    assert client.app.state.database.execute("select count(*) from catalogue_items where display_name = 'Helm'").fetchone()[0] == 1


def test_different_catalogue_and_save_builds_give_a_warning(tmp_path, monkeypatch):
    game = _install(tmp_path, build=200)
    _bundle(tmp_path)
    monkeypatch.setattr(
        api,
        "extract_unity_qdb_catalogue",
        lambda *args, **kwargs: UnityCatalogueResult(items=(_unity_item("Helm"),), gaps=()),
    )
    root = tmp_path / "saves"
    empty_save = _doc(_realm_inventory_schema(), b"\x00", b"\x02\x02\x00")
    _write(root / "SavesPTR202611" / STEAM_ID / "200" / f"Character_{GUID}.cerimal", empty_save)
    client = TestClient(create_app(AppSettings(data_root=tmp_path / "data", game_install=game, save_root=root)))
    client.post("/api/updates/game")

    assert client.post("/api/imports/auto").json()["warnings"] == []
    assert client.get("/api/status").json()["warnings"] == []

    _install(tmp_path, build=300)
    _write(root / "SavesPTR202611" / STEAM_ID / "300" / f"Character_{GUID}.cerimal", empty_save)
    [import_warning] = client.post("/api/imports/auto").json()["warnings"]
    status = client.get("/api/status").json()

    assert "build 200" in import_warning and "build 300" in import_warning
    assert (status["catalogueBuild"], status["importBuild"]) == (200, 300)
    assert len(status["warnings"]) == 1
