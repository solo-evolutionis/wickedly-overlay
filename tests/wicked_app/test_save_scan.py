from __future__ import annotations

import os
from pathlib import Path

from app.wicked_app.game_build import detect_save_build
from app.wicked_app.save_scan import extract_save_display_metadata, list_save_candidates, select_latest_save_files


def set_mtime(path: Path, timestamp: int) -> Path:
    os.utime(path, (timestamp, timestamp))
    return path


def write_file(path: Path, timestamp: int) -> Path:
    path.write_bytes(path.name.encode("utf-8"))
    return set_mtime(path, timestamp)


def test_detect_latest_save_build_picks_newest_numeric_folder_and_ignores_files(tmp_path):
    save_root = tmp_path / "DataStore"
    save_root.mkdir()
    (save_root / "AccountSettings_LOCAL.dat").write_bytes(b"settings")
    (save_root / "9").mkdir()
    (save_root / "100").mkdir()
    (save_root / "not-a-build").mkdir()

    assert detect_save_build(save_root) == save_root / "100"


def test_select_latest_save_files_chooses_newest_current_character_and_realm(tmp_path):
    build = tmp_path / "100"
    build.mkdir()
    old_character = write_file(build / "LOCAL_Character_A.cerimal", 100)
    new_character = write_file(build / "LOCAL_Character_B.cerimal", 300)
    write_file(build / "LOCAL_Character_C.cerimal.bak1", 500)
    write_file(build / "LOCAL_Realm_A.cerimal", 200)
    new_realm = write_file(build / "LOCAL_Realm_B.cerimal", 400)
    write_file(build / "LOCAL_Realm_C.cerimal.bak1", 600)

    selected = select_latest_save_files(build)

    assert selected.build_dir == build
    assert selected.character == new_character
    assert selected.realm == new_realm


def test_select_latest_save_files_prefers_character_with_local_realm_cache_match(tmp_path):
    save_root = tmp_path / "DataStore"
    build = save_root / "100"
    build.mkdir(parents=True)
    eldrith_id = "aaaaaaaa-0000-4000-8000-000000000001"
    brannoc_id = "aaaaaaaa-0000-4000-8000-000000000002"
    haven_id = "bbbbbbbb-0000-4000-8000-000000000001"
    missing_online_realm_id = "bbbbbbbb-0000-4000-8000-000000000002"
    eldrith = write_file(build / f"LOCAL_Character_{eldrith_id}.cerimal", 200)
    brannoc = write_file(build / f"LOCAL_Character_{brannoc_id}.cerimal", 300)
    haven = write_file(build / f"LOCAL_Realm_{haven_id}.cerimal", 200)
    (save_root / "RealmsCache_76561190000000000.txt").write_text(
        f"{eldrith_id}:{haven_id}\n{brannoc_id}:{missing_online_realm_id}\n",
        encoding="utf-8",
    )

    selected = select_latest_save_files(build, save_root=save_root)

    assert selected.build_dir == build
    assert selected.character == eldrith
    assert selected.realm == haven
    assert selected.character != brannoc


def test_list_save_candidates_returns_current_character_and_realm_files_newest_first(tmp_path):
    build = tmp_path / "100"
    build.mkdir()
    files = [
        (build / "LOCAL_Character_A.cerimal", 100),
        (build / "LOCAL_Realm_A.cerimal", 400),
        (build / "LOCAL_Character_B.cerimal", 300),
        (build / "LOCAL_Realm_B.cerimal", 200),
        (build / "LOCAL_Character_C.cerimal.bak1", 500),
        (build / "readme.txt", 600),
    ]
    for path, timestamp in files:
        path.write_bytes(path.name.encode("utf-8"))
        set_mtime(path, timestamp)

    candidates = list_save_candidates(build)

    assert [candidate.name for candidate in candidates] == [
        "LOCAL_Realm_A.cerimal",
        "LOCAL_Character_B.cerimal",
        "LOCAL_Realm_B.cerimal",
        "LOCAL_Character_A.cerimal",
    ]
    assert [candidate.kind for candidate in candidates] == ["realm", "character", "realm", "character"]
    assert candidates[0].as_api_dict() == {
        "kind": "realm",
        "path": str(build / "LOCAL_Realm_A.cerimal"),
        "name": "LOCAL_Realm_A.cerimal",
        "displayName": "Realm A",
        "shortId": "A",
        "modifiedAt": candidates[0].modified_at,
        "sizeBytes": len("LOCAL_Realm_A.cerimal"),
    }


def test_extract_save_display_metadata_reads_plain_character_and_realm_names(tmp_path):
    character = tmp_path / "76561190000000000_Character_aaaaaaaa-0000-4000-8000-000000000002.cerimal"
    realm = tmp_path / "76561190000000000_Realm_bbbbbbbb-0000-4000-8000-000000000001.cerimal"
    character.write_bytes(
        b"Quantum.CharacterMetadata"
        b"\x1eQuantum.CharacterCustomization0"
        b"\x03"
        + bytes.fromhex("a680bf88ff376541b014426f1d0f4057")
        + b"\x28\xb5/\xfdck\x8b\xa3\x1a-\x00\x95\x06\x00\xa4\n\x01\x00"
        + b"fBrannoc"
        + bytes.fromhex("d90dc82d8e4ea320")
    )
    realm.write_bytes(
        b"Quantum.RealmMetadata0Quantum.SaveDataCrossReferenceDefinitions.Source"
        b"\x16Quantum.MetadataCommon\x03"
        + bytes.fromhex("d7c77036d7db6b47a7086e2efa8ce202")
        + b"\x00JThe Haven"
        + bytes.fromhex("dff7c0501aa8f12f")
    )

    assert extract_save_display_metadata(character, "character").display_name == "Brannoc"
    assert extract_save_display_metadata(realm, "realm").display_name == "The Haven"


def test_save_name_stops_at_its_saved_length(tmp_path):
    character = tmp_path / "Character_aaaaaaaa-0000-4000-8000-000000000003.cerimal"
    for next_byte in (b"J", b"c", b"1"):
        character.write_bytes(b"Quantum.CharacterMetadata\x00\xd4\n\x01\x00>Eldrith" + next_byte + b"\x01\xa0W")

        assert extract_save_display_metadata(character, "character").display_name == "Eldrith"


def test_save_display_name_rejects_binary_suffix_noise():
    from app.wicked_app.save_scan import _clean_display_name

    assert _clean_display_name("The HavenGGJ") == "The Haven"
    assert _clean_display_name("Eldrith") == "Eldrith"
