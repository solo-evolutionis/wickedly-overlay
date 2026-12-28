from __future__ import annotations

import tempfile
import sys
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.wicked_app.api import create_app
from app.wicked_app.settings import AppSettings


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="wickedly-overlay-smoke-", ignore_cleanup_errors=True) as tmp:
        client = TestClient(create_app(AppSettings(data_root=Path(tmp) / "data")))
        response = client.get("/api/health", headers={"host": "127.0.0.1"})
        assert response.status_code == 200
        assert response.json() == {"ok": True, "app": "wickedly-overlay"}
    print("smoke passed")


if __name__ == "__main__":
    main()
