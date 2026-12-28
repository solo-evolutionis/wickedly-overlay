import pytest

from scripts.check_private import problems


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("saves/Character.cerimal", b""),
        ("quantumDatabase.bin", b""),
        ("data/assets/helm.json", b""),
        ("app/wicked_app/web/helm.png", b""),
        ("notes.md", b"7656119" + b"1" * 10),
        ("notes.md", b"C:" + rb"\Users\someone\game"),
        ("large.json", b" " * 1_000_001),
    ],
)
def test_private_files_are_refused(name, content):
    assert len(problems(name, content)) == 1


@pytest.mark.parametrize("name", ["docs/items.png", "app/wicked_app/app.ico", "app/wicked_app/api.py", "app/wicked_app/database.py"])
def test_files_of_the_app_are_accepted(name):
    assert problems(name, b"%LOCALAPPDATA%") == []
