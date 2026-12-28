from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path


DEFAULT_STEAM = Path(r"C:\Program Files (x86)\Steam")
GAME_IN_LIBRARY = Path("steamapps", "common", "NoRestForTheWicked")
DEFAULT_GAME_INSTALL = DEFAULT_STEAM / GAME_IN_LIBRARY
LIBRARY_PATH = re.compile(r'"path"\s+"((?:[^"\\]|\\.)*)"')


def steam_folder() -> Path:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                return Path(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError:
            pass
    return DEFAULT_STEAM


def find_game_install(steam: Path) -> Path:
    """Steam can keep games on several drives. It lists those folders in one file."""
    try:
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    libraries = [steam, *(Path(path.replace(r"\\", "\\")) for path in LIBRARY_PATH.findall(text))]
    installs = [library / GAME_IN_LIBRARY for library in libraries]
    return next((install for install in installs if install.is_dir()), DEFAULT_GAME_INSTALL)


def default_save_root() -> Path:
    return Path.home() / "AppData" / "LocalLow" / "Moon Studios" / "NoRestForTheWicked"


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_data_root() -> Path:
    env_value = os.getenv("WICKED_APP_DATA_ROOT")
    if env_value:
        return Path(env_value).expanduser().resolve()
    return project_root() / "data"


@dataclass(frozen=True)
class AppSettings:
    data_root: Path
    game_install: Path = DEFAULT_GAME_INSTALL
    save_root: Path | None = None

    @classmethod
    def from_env(cls) -> "AppSettings":
        chosen_install = os.getenv("WICKED_GAME_INSTALL")
        game_install = Path(chosen_install).expanduser() if chosen_install else find_game_install(steam_folder())
        save_value = os.getenv("WICKED_SAVE_ROOT")
        return cls(
            data_root=default_data_root(),
            game_install=game_install.resolve(),
            save_root=Path(save_value).expanduser().resolve() if save_value else default_save_root(),
        )
