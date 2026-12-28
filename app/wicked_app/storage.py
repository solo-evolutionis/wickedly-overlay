from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from .settings import AppSettings


@dataclass(frozen=True)
class StoragePaths:
    data_root: Path
    imports: Path
    assets: Path
    scratch: Path
    database: Path


def ensure_storage(settings: AppSettings) -> StoragePaths:
    data_root = settings.data_root
    paths = StoragePaths(
        data_root=data_root,
        imports=data_root / "imports",
        assets=data_root / "assets",
        scratch=data_root / "scratch",
        database=data_root / "wicked.sqlite3",
    )
    for path in (paths.data_root, paths.imports, paths.assets, paths.scratch):
        path.mkdir(parents=True, exist_ok=True)
    return paths


def remove_files_of_version_1(paths: StoragePaths) -> None:
    """Version 1.0 kept a second copy of every uploaded save, and other pictures of the merchants."""
    uploads, pictures = paths.scratch / "manual-save-imports", paths.assets / "ui"
    for path in [
        *uploads.glob("*/[0-9][0-9][0-9]-*.cerimal"),
        *pictures.glob("portrait-*.png"),
        *pictures.glob("shop-*.png"),
    ]:
        path.unlink(missing_ok=True)
    for folder in [*uploads.glob("*/"), uploads]:
        with suppress(OSError):  # a folder with other files stays
            folder.rmdir()
