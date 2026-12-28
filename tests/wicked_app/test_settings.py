import pytest

from app.wicked_app.settings import DEFAULT_GAME_INSTALL, GAME_IN_LIBRARY, AppSettings, find_game_install


def test_the_game_is_found_on_another_drive(tmp_path):
    steam, other = tmp_path / "steam", tmp_path / "games drive"
    (steam / "steamapps").mkdir(parents=True)
    (other / GAME_IN_LIBRARY).mkdir(parents=True)
    paths = "".join(f'"{index}" {{ "path"\t\t"{str(path).replace(chr(92), chr(92) * 2)}" }}\n' for index, path in enumerate((steam, other)))
    (steam / "steamapps" / "libraryfolders.vdf").write_text(f'"libraryfolders" {{ {paths} }}', encoding="utf-8")

    assert find_game_install(steam) == other / GAME_IN_LIBRARY


def test_the_game_is_found_without_the_list_of_folders(tmp_path):
    (tmp_path / GAME_IN_LIBRARY).mkdir(parents=True)

    assert find_game_install(tmp_path) == tmp_path / GAME_IN_LIBRARY
    assert find_game_install(tmp_path / "no steam") == DEFAULT_GAME_INSTALL


@pytest.mark.parametrize("chosen", ["", "chosen"])
def test_a_chosen_folder_wins(tmp_path, monkeypatch, chosen):
    monkeypatch.setattr("app.wicked_app.settings.steam_folder", lambda: tmp_path)
    (tmp_path / GAME_IN_LIBRARY).mkdir(parents=True)
    monkeypatch.setenv("WICKED_GAME_INSTALL", str(tmp_path / chosen) if chosen else "")

    expected = tmp_path / chosen if chosen else tmp_path / GAME_IN_LIBRARY
    assert AppSettings.from_env().game_install == expected.resolve()
