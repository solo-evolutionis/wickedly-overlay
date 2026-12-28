import subprocess

import pytest

from app.wicked_app import app_update
from app.wicked_app.app_update import AppUpdate


def _git(folder, *arguments):
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, *arguments], cwd=folder, check=True, capture_output=True)


def _publish(source, text):
    (source / "pyproject.toml").write_text(f'[project]\nversion = "{text}"\n')
    _git(source, "add", ".")
    _git(source, "commit", "-m", f"feat: version {text}")


@pytest.fixture
def folders(tmp_path):
    source, copy = tmp_path / "source", tmp_path / "copy"
    source.mkdir()
    _git(source, "init", "-b", "main")
    _publish(source, "1.0")
    _git(tmp_path, "clone", str(source), str(copy))
    return source, copy


def test_a_new_version_is_found_and_installed(folders):
    source, copy = folders
    restarts = []
    update = AppUpdate(copy, restart=lambda: restarts.append(True))
    update.check()
    assert (update.as_api_dict()["checked"], update.as_api_dict()["newer"]) == (True, 0)

    _publish(source, "1.1")
    (copy / "data").mkdir()
    (copy / "data" / "wicked.sqlite3").write_text("my builds")
    update.check()
    assert update.as_api_dict()["changes"] == ["feat: version 1.1"]

    update.install()
    state = update.as_api_dict()
    assert state["version"].startswith("1.1 (")
    assert (state["newer"], restarts) == (0, [True])
    assert (copy / "data" / "wicked.sqlite3").read_text() == "my builds"


def test_changed_files_are_not_overwritten(folders):
    source, copy = folders
    _publish(source, "1.1")
    (copy / "pyproject.toml").write_text('[project]\nversion = "mine"\n')
    update = AppUpdate(copy)

    update.check()
    assert "changed on this PC" in update.as_api_dict()["blocked"]
    with pytest.raises(ValueError, match="changed on this PC"):
        update.install()
    assert "mine" in (copy / "pyproject.toml").read_text()


def test_a_copy_without_git_or_online_branch_says_why(folders, tmp_path):
    source, _copy = folders
    loose = tmp_path / "loose"
    loose.mkdir()
    (loose / "pyproject.toml").write_text('[project]\nversion = "1.0"\n')

    assert AppUpdate(loose).as_api_dict()["blocked"]
    assert "online branch" in AppUpdate(source).as_api_dict()["blocked"]


def test_no_connection_is_an_error_and_not_a_new_version(folders):
    source, copy = folders
    source.rename(source.with_name("gone"))
    update = AppUpdate(copy)

    update.check()

    assert update.error.startswith("The app could not look for a new version.")
    assert update.as_api_dict()["checked"] is False
    with pytest.raises(ValueError, match="could not be installed"):
        update.install()


def test_the_ssh_program_of_the_player_is_used(tmp_path, monkeypatch):
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    subprocess.run(["git", "config", "core.sshCommand", "C:/Windows/ssh.exe"], cwd=tmp_path, check=True)

    assert app_update._ssh_command(tmp_path) == "C:/Windows/ssh.exe"

