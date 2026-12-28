from __future__ import annotations

from pathlib import Path

import pytest

from app.wicked_app.file_safety import CopyLimitExceeded, copy_source_file, safe_relative_name


def test_copy_limit_exceeded_is_runtime_error_subclass():
    assert issubclass(CopyLimitExceeded, RuntimeError)


def test_safe_relative_name_removes_drive_and_parent_segments():
    source = Path(r"C:\Game\Folder\..\catalog.bin")

    assert safe_relative_name(source) == "catalog.bin"


def test_copy_source_file_copies_into_project_storage(tmp_path):
    source = tmp_path / "source" / "catalog.bin"
    source.parent.mkdir()
    source.write_bytes(b"catalogue")
    target_root = tmp_path / "storage"

    result = copy_source_file(source, target_root, source_kind="game")

    assert result.original_path == source
    assert result.copied_path == target_root / "game" / "catalog.bin"
    assert result.copied_path.read_bytes() == b"catalogue"
    assert source.read_bytes() == b"catalogue"


def test_copy_source_file_uses_collision_safe_name_for_same_basename(tmp_path):
    first = tmp_path / "source-a" / "catalog.bin"
    second = tmp_path / "source-b" / "catalog.bin"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    target_root = tmp_path / "storage"

    first_result = copy_source_file(first, target_root, source_kind="game")
    second_result = copy_source_file(second, target_root, source_kind="game")

    assert first_result.copied_path == target_root / "game" / "catalog.bin"
    assert first_result.copied_path.read_bytes() == b"first"
    assert second_result.copied_path != first_result.copied_path
    assert second_result.copied_path.read_bytes() == b"second"


@pytest.mark.parametrize("unsafe_source_kind", ["", "../escaped", r"..\escaped", "/absolute", r"C:\absolute", "game/aa"])
def test_copy_source_file_rejects_unsafe_source_kind_values(tmp_path, unsafe_source_kind):
    source = tmp_path / "source" / "catalog.bin"
    source.parent.mkdir()
    source.write_bytes(b"catalogue")
    target_root = tmp_path / "storage"

    with pytest.raises(RuntimeError, match="Unsafe copy target"):
        copy_source_file(source, target_root, source_kind=unsafe_source_kind)

    assert not (tmp_path / "escaped" / "catalog.bin").exists()


def test_copy_source_file_keeps_copied_path_under_target_root(tmp_path):
    source = tmp_path / "source" / "catalog.bin"
    source.parent.mkdir()
    source.write_bytes(b"catalogue")
    target_root = tmp_path / "storage"

    result = copy_source_file(source, target_root, source_kind="game")

    assert result.copied_path.resolve().is_relative_to(target_root.resolve())


def test_copy_source_file_rejects_large_files_by_default(tmp_path):
    source = tmp_path / "huge.bundle"
    source.write_bytes(b"x" * 11)

    with pytest.raises(CopyLimitExceeded):
        copy_source_file(source, tmp_path / "storage", source_kind="game", max_bytes=10)
