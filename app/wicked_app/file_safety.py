from __future__ import annotations

import hashlib
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path


class CopyLimitExceeded(RuntimeError):
    """Raised when a source file is too large for safe local copying."""


class UnsafeCopyTarget(RuntimeError):
    """Raised when a copy target would escape controlled storage."""


@dataclass(frozen=True)
class CopyResult:
    original_path: Path
    copied_path: Path
    size_bytes: int
    source_kind: str


def safe_relative_name(source: Path) -> str:
    safe_name = source.name or "source"
    return safe_name.replace("/", "_").replace("\\", "_")


def collision_safe_path(target_dir: Path, original_path: Path) -> Path:
    copied_path = target_dir / safe_relative_name(original_path)
    if not copied_path.exists():
        return copied_path

    digest = hashlib.sha256(str(original_path).encode("utf-8")).hexdigest()[:12]
    stem = copied_path.stem
    suffix = copied_path.suffix
    candidate = target_dir / f"{stem}-{digest}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = target_dir / f"{stem}-{digest}-{counter}{suffix}"
        counter += 1
    return candidate


def remove_older_copies(copied_path: Path, original_path: Path) -> None:
    """Delete the other copies with a name that collision_safe_path gives to this file."""
    name = Path(safe_relative_name(original_path))
    name_of_a_copy = re.compile(rf"{re.escape(name.stem)}(-[0-9a-f]{{12}}(-\d+)?)?{re.escape(name.suffix)}")
    for path in copied_path.parent.iterdir():
        if path != copied_path and name_of_a_copy.fullmatch(path.name):
            with suppress(OSError):  # a copy that is in use goes after the next save
                path.unlink()


def validate_source_kind(source_kind: str) -> None:
    kind_path = Path(source_kind)
    if (
        not source_kind
        or kind_path.is_absolute()
        or "/" in source_kind
        or "\\" in source_kind
        or source_kind in {".", ".."}
        or ".." in kind_path.parts
    ):
        raise UnsafeCopyTarget(f"Unsafe copy target source_kind: {source_kind!r}")


def copy_source_file(
    source: Path,
    target_root: Path,
    *,
    source_kind: str,
    max_bytes: int = 50_000_000,
) -> CopyResult:
    validate_source_kind(source_kind)

    original_path = source.expanduser().resolve(strict=True)
    size_bytes = original_path.stat().st_size
    if size_bytes > max_bytes:
        raise CopyLimitExceeded(f"{original_path} is {size_bytes} bytes, above the {max_bytes} byte limit")

    resolved_target_root = target_root.expanduser().resolve()
    target_dir = (resolved_target_root / source_kind).resolve()
    if not target_dir.is_relative_to(resolved_target_root):
        raise UnsafeCopyTarget(f"Unsafe copy target escaped storage root: {target_dir}")

    target_dir.mkdir(parents=True, exist_ok=True)
    copied_path = collision_safe_path(target_dir, original_path)
    shutil.copy2(original_path, copied_path)

    return CopyResult(
        original_path=original_path,
        copied_path=copied_path,
        size_bytes=size_bytes,
        source_kind=source_kind,
    )
