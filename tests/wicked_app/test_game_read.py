import pytest
from fastapi.testclient import TestClient

from app.wicked_app import api
from app.wicked_app.database import search_owned_items, upsert_owned_item
from app.wicked_app.settings import AppSettings
from app.wicked_app.unity_catalogue import UnityCatalogueResult


HELM = {
    "catalogue_id": "local:item:reapers-grimace",
    "record_type": "item",
    "display_name": "Reaper's Grimace",
    "category_slug": "armor",
    "image_path": "assets/catalogue/reapers-grimace.png",
    "raw_identifiers": ["reapersGrimace"],
    "extraction_status": "unity-qdb",
}


@pytest.fixture
def client(tmp_path):
    game = tmp_path / "game"
    bundle = game / "NoRestForTheWicked_Data" / "StreamingAssets" / "aa" / "StandaloneWindows64" / "qdb_assets_all_test.bundle"
    bundle.parent.mkdir(parents=True)
    bundle.write_bytes(b"not a real bundle")
    return TestClient(api.create_app(AppSettings(data_root=tmp_path / "data", game_install=game, save_root=tmp_path / "saves")))


def _read_game(client, monkeypatch, *items):
    monkeypatch.setattr(
        api, "extract_unity_qdb_catalogue", lambda *_arguments, **_options: UnityCatalogueResult(items=items, gaps=())
    )
    return client.post("/api/updates/game")


def _names(client):
    rows = client.app.state.database.execute("select display_name from catalogue_items where record_type = 'item'")
    return [row["display_name"] for row in rows]


def test_a_game_read_replaces_the_item_list(client, monkeypatch):
    first = _read_game(client, monkeypatch, HELM)
    second = _read_game(client, monkeypatch, {**HELM, "catalogue_id": "local:item:axe", "display_name": "Axe"})

    assert (first.status_code, first.json()) == (200, {"items": 1, "warnings": []})
    assert second.status_code == 200
    assert _names(client) == ["Axe"]


def test_your_items_stay_but_lose_their_link_until_the_save_is_read(client, monkeypatch):
    _read_game(client, monkeypatch, HELM)
    upsert_owned_item(
        client.app.state.database,
        {
            "owned_id": "owned:1",
            "import_run_id": "import:1",
            "source_file_copy": "stash.cerimal",
            "source_location": "stash/0",
            "raw_identifiers": ["reapersGrimace"],
            "catalogue_id": HELM["catalogue_id"],
            "modifier_rolls": [],
            "parser_confidence": 0.9,
        },
    )

    _read_game(client, monkeypatch, HELM)

    [item] = search_owned_items(client.app.state.database, "")
    assert item["catalogue_id"] is None


def test_the_game_is_read_even_when_the_save_cannot_be_read(client, monkeypatch, tmp_path):
    save = tmp_path / "saves" / "DataStore" / "100" / "Realm_A.cerimal"
    save.parent.mkdir(parents=True)
    save.write_bytes(b"no save")

    [warning] = _read_game(client, monkeypatch, HELM).json()["warnings"]

    assert "Realm_A.cerimal cannot be read" in warning
    assert _names(client) == ["Reaper's Grimace"]


def test_a_missing_game_gives_a_clear_message(tmp_path):
    client = TestClient(api.create_app(AppSettings(data_root=tmp_path / "data", game_install=tmp_path / "none", save_root=None)))

    response = client.post("/api/updates/game")

    assert response.status_code == 409
    assert "were not found" in response.json()["detail"]


def test_pictures_are_served(client, tmp_path):
    picture = tmp_path / "data" / "assets" / "catalogue" / "helm.png"
    picture.parent.mkdir(parents=True)
    picture.write_bytes(b"picture")

    assert client.get("/assets/catalogue/helm.png").content == b"picture"
