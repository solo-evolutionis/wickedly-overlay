import pytest
from fastapi.testclient import TestClient

from app.wicked_app.api import create_app
from app.wicked_app.settings import AppSettings


@pytest.mark.parametrize(
    ("method", "headers", "status"),
    [
        ("GET", {"host": "127.0.0.1:8765"}, 200),
        ("GET", {"host": "localhost:8765"}, 200),
        ("GET", {"host": "evil.example"}, 403),
        ("GET", {"host": "192.168.1.5:8765"}, 403),
        ("POST", {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}, 200),
        ("POST", {"host": "127.0.0.1:8765", "origin": "https://evil.example"}, 403),
        ("POST", {"host": "127.0.0.1:8765", "origin": "null"}, 403),
    ],
)
def test_a_website_cannot_use_the_app(tmp_path, monkeypatch, method, headers, status):
    monkeypatch.setattr("app.wicked_app.app_update.AppUpdate.check", lambda self: None)
    client = TestClient(create_app(AppSettings(data_root=tmp_path, game_install=tmp_path / "game", save_root=None)))
    path = "/api/app" if method == "GET" else "/api/app/check"

    response = client.request(method, path, headers=headers)

    assert response.status_code == status
    if status == 200:
        assert response.headers["content-security-policy"] == "frame-ancestors 'none'"
