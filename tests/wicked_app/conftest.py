import urllib.request

import pytest

from app.wicked_app import local_only


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    def refuse(*_arguments, **_options):
        pytest.fail("tests do not use the internet")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


@pytest.fixture(autouse=True)
def test_client_is_local(monkeypatch):
    monkeypatch.setattr(local_only, "LOCAL_NAMES", {*local_only.LOCAL_NAMES, "testserver"})
