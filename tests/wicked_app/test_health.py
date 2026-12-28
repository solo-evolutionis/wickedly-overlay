from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.wicked_app.api import create_app
from app.wicked_app.settings import AppSettings, default_data_root


def test_health_route_returns_ok(tmp_path):
    settings = AppSettings(data_root=tmp_path / "data")
    client = TestClient(create_app(settings))

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"ok": True, "app": "wickedly-overlay"}


def test_status_route_creates_project_controlled_directories(tmp_path):
    settings = AppSettings(data_root=tmp_path / "data")
    client = TestClient(create_app(settings))

    response = client.get("/api/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["dataRoot"] == str(tmp_path / "data")
    assert payload["directories"]["imports"].endswith("imports")
    assert payload["directories"]["assets"].endswith("assets")
    assert payload["directories"]["scratch"].endswith("scratch")
    assert (tmp_path / "data" / "imports").is_dir()
    assert (tmp_path / "data" / "assets").is_dir()
    assert (tmp_path / "data" / "scratch").is_dir()


def test_default_data_root_is_project_controlled_when_cwd_changes(tmp_path, monkeypatch):
    monkeypatch.delenv("WICKED_APP_DATA_ROOT", raising=False)
    monkeypatch.chdir(tmp_path)

    repo_root = Path(__file__).resolve().parents[2]

    assert default_data_root() == repo_root / "data"


def test_default_data_root_uses_env_override(tmp_path, monkeypatch):
    data_root = tmp_path / "custom-data"
    monkeypatch.setenv("WICKED_APP_DATA_ROOT", str(data_root))

    assert default_data_root() == data_root.resolve()


def test_runner_script_help_imports_app_from_repo_root():
    repo_root = Path(__file__).resolve().parents[2]

    result = subprocess.run(
        [sys.executable, "scripts/run.py", "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Run Wickedly Overlay." in result.stdout


def test_runner_help_does_not_initialize_app_storage(tmp_path):
    repo_root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    data_root = tmp_path / "help-data"
    env["WICKED_APP_DATA_ROOT"] = str(data_root)

    result = subprocess.run(
        [sys.executable, "scripts/run.py", "--help"],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Run Wickedly Overlay." in result.stdout
    assert not data_root.exists()


def test_page_modules_exist_and_use_player_words(tmp_path):
    web_root = Path(__file__).resolve().parents[2] / "app" / "wicked_app" / "web"
    modules = sorted(web_root.rglob("*.js"))
    client = TestClient(create_app(AppSettings(data_root=tmp_path, game_install=tmp_path / "game", save_root=None)))

    assert 'src="/static/main.js"' in client.get("/").text
    for module in modules:
        source = module.read_text(encoding="utf-8")
        for imported in re.findall(r'from "(\.[^"]+)"', source):
            assert (module.parent / imported).is_file(), f"{module.name} imports {imported}"
        for word in ("DataAsset", "decoded", "slug, or identifier", "Diagnostics"):
            assert word not in source, f"{module.name} shows {word}"
    assert client.get("/static/pages/next-stop.js").headers["cache-control"] == "no-cache"
