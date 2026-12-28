from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from .game_build import save_file_identity, save_files


NAME_TOKEN = re.compile(rb"[A-Za-z][A-Za-z0-9 _'\-]{2,48}")
GUID_TEXT_PATTERN = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
REALMS_CACHE_PAIR_PATTERN = re.compile(
    rf"(?P<character>{GUID_TEXT_PATTERN})\s*:\s*(?P<realm>{GUID_TEXT_PATTERN})",
    re.IGNORECASE,
)
METADATA_MARKERS = {
    "character": (b"Quantum.CharacterMetadata", b"CharacterMetadata"),
    "realm": (b"Quantum.RealmMetadata", b"RealmMetadata"),
}
NOISE_NAME_TOKENS = {
    "character",
    "charactercustomization0",
    "charactercustomization0quantum",
    "charactermetadata",
    "common",
    "female",
    "gender",
    "male",
    "metadatacommon",
    "photon",
    "quantum",
    "realmmetadata",
    "realmmetadata0quantum",
    "savedatacrossreferencedefinitions",
    "source",
    "system",
}


@dataclass(frozen=True)
class SelectedSaveFiles:
    build_dir: Path
    character: Path | None
    realm: Path | None


@dataclass(frozen=True)
class SaveDisplayMetadata:
    display_name: str
    short_id: str


@dataclass(frozen=True)
class SaveCandidate:
    kind: str
    path: Path
    name: str
    display_name: str
    short_id: str
    modified_at: float
    size_bytes: int

    def as_api_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "path": str(self.path),
            "name": self.name,
            "displayName": self.display_name,
            "shortId": self.short_id,
            "modifiedAt": self.modified_at,
            "sizeBytes": self.size_bytes,
        }


def newest_save_file(build_dir: Path, kind: str) -> Path | None:
    return max(save_files(build_dir, kind), key=lambda path: path.stat().st_mtime, default=None)


def _sort_files_by_mtime(files: list[Path]) -> list[Path]:
    return sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)


def short_save_id(path: Path) -> str:
    identity = save_file_identity(path)
    raw_id = identity[1] if identity else path.stem
    if "-" in raw_id and len(raw_id) > 8:
        return raw_id[-4:]
    return raw_id


def fallback_save_display_name(path: Path, kind: str) -> str:
    return f"{kind.title()} {short_save_id(path)}"


def clean_save_name_token(raw: bytes) -> str:
    value = raw.decode("ascii", errors="ignore")
    return _clean_display_name(value)


def _clean_display_name(value: str) -> str:
    text = re.sub(r"\s+", " ", str(value or "").strip(" \x00\t\r\n'\"-")).strip()
    if len(text) > 3 and text[0].isalpha() and text[1].isupper() and text[2].islower():
        text = text[1:].strip()
    noise_match = re.search(r"\s+([A-Z]{2,4})$", text)
    if noise_match:
        return text[: -len(noise_match.group(1))].strip()
    for suffix_len in range(4, 1, -1):
        suffix = text[-suffix_len:]
        if len(text) <= suffix_len:
            continue
        if suffix.isalpha() and suffix.isupper():
            prefix = text[:-suffix_len]
            if prefix and prefix[-1].isalpha() and not prefix[-1].isupper():
                return prefix.rstrip()
    return text


def is_plausible_save_name(value: str) -> bool:
    normalized = value.lower()
    if not value or normalized in NOISE_NAME_TOKENS:
        return False
    if value.isdigit() or len(value) > 40:
        return False
    if normalized.startswith(("quantum.", "photon.", "system.")):
        return False
    if "metadata" in normalized or "savedata" in normalized:
        return False
    return any(character.islower() for character in value)


def extract_plain_save_name(data: bytes, kind: str) -> str | None:
    for marker in METADATA_MARKERS.get(kind, ()):
        marker_position = data.find(marker)
        if marker_position < 0:
            continue
        window = data[marker_position : marker_position + 512]
        for match in NAME_TOKEN.finditer(window):
            value = clean_save_name_token(match.group(0))
            if is_plausible_save_name(value):
                return _cut_to_saved_length(window, value)
    return None


def _cut_to_saved_length(window: bytes, value: str) -> str:
    # The byte before the name holds its length, so letters after that length are the next field.
    start = window.find(value.encode("ascii"))
    length = window[start - 1] >> 3 if start > 0 else 0
    return value[:length] if 3 <= length < len(value) else value


def extract_save_display_metadata(path: Path, kind: str) -> SaveDisplayMetadata:
    fallback = fallback_save_display_name(path, kind)
    try:
        data = path.read_bytes()
    except OSError:
        return SaveDisplayMetadata(display_name=fallback, short_id=short_save_id(path))

    display_name = extract_plain_save_name(data, kind) or fallback
    display_name = _clean_display_name(display_name)
    return SaveDisplayMetadata(display_name=display_name, short_id=short_save_id(path))


def list_save_candidates(build_dir: Path) -> list[SaveCandidate]:
    candidates: list[SaveCandidate] = []
    for kind in ("character", "realm"):
        for path in save_files(build_dir, kind):
            stat = path.stat()
            metadata = extract_save_display_metadata(path, kind)
            candidates.append(
                SaveCandidate(
                    kind=kind,
                    path=path,
                    name=path.name,
                    display_name=metadata.display_name,
                    short_id=metadata.short_id,
                    modified_at=stat.st_mtime,
                    size_bytes=stat.st_size,
                )
            )
    return sorted(candidates, key=lambda candidate: candidate.modified_at, reverse=True)


def _save_guid(path: Path) -> str | None:
    identity = save_file_identity(path)
    return identity[1].lower() if identity else None


def _local_realm_cache(save_root: Path | None) -> dict[str, str]:
    if save_root is None or not save_root.exists() or not save_root.is_dir():
        return {}
    cache_files = _sort_files_by_mtime(list(save_root.glob("RealmsCache_*.txt")))
    mappings: dict[str, str] = {}
    for cache_path in cache_files:
        try:
            cache_text = cache_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in REALMS_CACHE_PAIR_PATTERN.finditer(cache_text):
            character_guid = match.group("character").lower()
            realm_guid = match.group("realm").lower()
            mappings.setdefault(character_guid, realm_guid)
    return mappings


def _paired_local_save_files(
    characters: list[Path],
    realms: list[Path],
    save_root: Path | None,
) -> tuple[Path | None, Path | None]:
    cached_realms = _local_realm_cache(save_root)
    if not cached_realms:
        return None, None

    local_realms_by_guid: dict[str, Path] = {}
    for realm in _sort_files_by_mtime(realms):
        realm_guid = _save_guid(realm)
        if realm_guid and realm_guid not in local_realms_by_guid:
            local_realms_by_guid[realm_guid] = realm
    if not local_realms_by_guid:
        return None, None

    for character in _sort_files_by_mtime(characters):
        character_guid = _save_guid(character)
        if not character_guid:
            continue
        local_realm = local_realms_by_guid.get(cached_realms.get(character_guid, ""))
        if local_realm is not None:
            return character, local_realm
    return None, None


def select_latest_save_files(build_dir: Path, *, save_root: Path | None = None) -> SelectedSaveFiles:
    characters = save_files(build_dir, "character")
    realms = save_files(build_dir, "realm")
    paired_character, paired_realm = _paired_local_save_files(characters, realms, save_root or build_dir.parent)
    return SelectedSaveFiles(
        build_dir=build_dir,
        character=paired_character or newest_save_file(build_dir, "character"),
        realm=paired_realm or newest_save_file(build_dir, "realm"),
    )
