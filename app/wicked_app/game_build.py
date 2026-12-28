from __future__ import annotations

import json
import re
from pathlib import Path


GAME_DATA_DIR = "NoRestForTheWicked_Data"
SAVE_BUILD_PATTERN = re.compile(r"\d{1,9}")
SAVE_BUILD_LAYOUTS = (
    "*",  # save root is already the folder that holds the builds
    "DataStore/*",
    "Saves*/*/*",  # Saves<branch>/<steam id>/<build>
)
SAVE_FILE_PATTERN = re.compile(r"(?:^|_)(?P<kind>Character|Realm)_(?P<id>.+)$", re.IGNORECASE)
BUNDLE_PATTERNS = {
    "qdb": "qdb_assets_all_*.bundle",
    "monoscripts": "*_monoscripts_*.bundle",
    "static assets": "static_assets_all_*.bundle",
    "world assets": "world_assets_all_*.bundle",
}
ZSTD_DICTIONARY_MAGIC = b"\x37\xa4\x30\xec"
SAVE_DICTIONARY_SIZE = 112_640


def installed_build_number(game_install: Path) -> int | None:
    path = game_install / GAME_DATA_DIR / "StreamingAssets" / "build_version.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    build = payload.get("BuildID") if isinstance(payload, dict) else None
    return build if isinstance(build, int) else None


def installed_bundle_dir(game_install: Path) -> Path:
    return game_install / GAME_DATA_DIR / "StreamingAssets" / "aa" / "StandaloneWindows64"


def find_bundles(bundle_dir: Path) -> dict[str, Path]:
    bundles: dict[str, Path] = {}
    for name, pattern in BUNDLE_PATTERNS.items():
        matches = [path for path in bundle_dir.glob(pattern) if path.is_file()]
        if matches:
            bundles[name] = max(matches, key=lambda path: path.stat().st_mtime)
    return bundles


def save_build_number(save_file: Path) -> int | None:
    folder = save_file.parent.name
    return int(folder) if SAVE_BUILD_PATTERN.fullmatch(folder) else None


def list_save_builds(save_root: Path) -> list[Path]:
    builds = {
        path
        for layout in SAVE_BUILD_LAYOUTS
        for path in save_root.glob(layout)
        if SAVE_BUILD_PATTERN.fullmatch(path.name) and path.is_dir()
    }
    return sorted(builds, key=lambda path: (int(path.name), path.stat().st_mtime), reverse=True)


def detect_save_build(save_root: Path, installed_build: int | None = None) -> Path | None:
    builds = list_save_builds(save_root)
    builds_with_saves = [build for build in builds if save_files(build)]
    installed = [build for build in builds_with_saves if int(build.name) == installed_build]
    return next(iter(installed or builds_with_saves or builds), None)


def save_files(build_dir: Path, kind: str | None = None) -> list[Path]:
    if not build_dir.is_dir():
        return []
    return [
        path
        for path in build_dir.glob("*.cerimal")
        if path.is_file() and (found := save_file_identity(path)) and kind in (None, found[0])
    ]


def save_file_identity(path: Path) -> tuple[str, str] | None:
    match = SAVE_FILE_PATTERN.search(path.stem)
    return (match["kind"].lower(), match["id"]) if match else None


def find_save_dictionary(game_install: Path, dictionary_id: int) -> bytes | None:
    path = game_install / GAME_DATA_DIR / "il2cpp_data" / "Metadata" / "global-metadata.dat"
    try:
        metadata = path.read_bytes()
    except OSError:
        return None
    start = metadata.find(ZSTD_DICTIONARY_MAGIC + dictionary_id.to_bytes(4, "little"))
    return metadata[start : start + SAVE_DICTIONARY_SIZE] if start >= 0 else None
