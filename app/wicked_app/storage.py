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

    def as_api_dict(self) -> dict[str, str]:
        return {
            "imports": str(self.imports),
            "assets": str(self.assets),
            "scratch": str(self.scratch),
        }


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
    """Version 1.0 kept every uploaded save here, next to its copy in imports."""
    uploads = paths.scratch / "manual-save-imports"
    for path in uploads.glob("*/[0-9][0-9][0-9]-*.cerimal"):
        path.unlink(missing_ok=True)
    for folder in [*uploads.glob("*/"), uploads]:
        with suppress(OSError):  # a folder with other files stays
            folder.rmdir()
