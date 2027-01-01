from pathlib import Path

import pytest

from scripts.release import next_version, release_changelog, set_version


ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize(
    ("commits", "version"),
    [
        (["fix: read the shop"], "1.2.4"),
        (["perf: read a save once", "docs: explain it"], "1.2.4"),
        (["fix: read the shop", "feat: show the build"], "1.3.0"),
        (["feat(builds): show the build"], "1.3.0"),
        (["feat!: new database"], "2.0.0"),
        (["fix: new database\n\nBREAKING CHANGE: old builds are gone"], "2.0.0"),
        (["docs: explain it", "refactor: move it", "Merge a branch"], None),
        ([], None),
    ],
)
def test_next_version(commits, version):
    assert next_version("1.2.3", commits) == version


def test_waiting_changes_move_to_their_version():
    text, notes = release_changelog("# Changelog\n\n## Not released yet\n\n### New\n\n- A list.\n\n## 1.0.0\n\n- First.\n", "1.1.0", "2027-01-01", [])
    assert notes == "### New\n\n- A list."
    assert text == "# Changelog\n\n## Not released yet\n\n## 1.1.0 (2027-01-01)\n\n### New\n\n- A list.\n\n## 1.0.0\n\n- First.\n"


def test_commit_titles_when_nobody_wrote_the_changes():
    changelog = "# Changelog\n\n## Not released yet\n\n## 1.1.0\n\n- A list.\n"
    text, notes = release_changelog(changelog, "1.1.1", "2027-01-02", ["fix: read the shop\n\nBody", "docs: explain it"])
    assert notes == "- Read the shop."
    assert text == "# Changelog\n\n## Not released yet\n\n## 1.1.1 (2027-01-02)\n\n- Read the shop.\n\n## 1.1.0\n\n- A list.\n"


def test_changelog_without_a_place_for_changes():
    with pytest.raises(ValueError):
        release_changelog("# Changelog\n", "1.1.0", "2027-01-01", [])


@pytest.mark.parametrize("name", ["pyproject.toml", "uv.lock"])
def test_only_the_version_of_the_app_changes(name):
    old = (ROOT / name).read_text(encoding="utf-8")
    new = set_version(old, "9.8.7")
    changed = [line for before, line in zip(old.splitlines(), new.splitlines(), strict=True) if before != line]
    assert changed == ['version = "9.8.7"']
