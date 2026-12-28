import pytest
from fastapi.testclient import TestClient

from app.wicked_app import server
from app.wicked_app.api import create_app
from app.wicked_app.settings import AppSettings


@pytest.mark.parametrize("has_window", [True, False])
def test_a_second_start_shows_the_app_that_runs(monkeypatch, has_window):
    told = []
    monkeypatch.setattr(server, "is_running", lambda address: True)
    monkeypatch.setattr(server, "show_running_app", lambda address: has_window)
    monkeypatch.setattr(server, "tell", told.append)
    monkeypatch.setattr(server, "create_app", lambda *_arguments, **_options: pytest.fail("started twice"))

    server.main(port=1, open_window=True)

    assert len(told) == (0 if has_window else 1)


def test_a_pc_without_webview2_gets_a_message_and_no_browser(monkeypatch):
    told = []
    monkeypatch.setattr(server, "is_running", lambda address: False)
    monkeypatch.setattr("app.wicked_app.window.can_open", lambda: False)
    monkeypatch.setattr(server, "tell", told.append)
    monkeypatch.setattr(server, "create_app", lambda *_arguments, **_options: pytest.fail("started without a window"))

    server.main(port=1, open_window=True)

    assert "WebView2" in told[0]


@pytest.mark.parametrize(("has_window", "status"), [(True, 200), (False, 409)])
def test_the_window_can_be_shown_again(tmp_path, has_window, status):
    shown = []
    settings = AppSettings(data_root=tmp_path, game_install=tmp_path / "game", save_root=None)
    client = TestClient(create_app(settings, show_window=(lambda: shown.append(True)) if has_window else None))

    assert client.post("/api/app/show").status_code == status
    assert shown == [True] * has_window
