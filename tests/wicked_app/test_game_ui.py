from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from app.wicked_app.game_ui import FONTS, SPRITES, PictureWriter, export_game_ui


def _object(kind: str, name: str, content: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(type=SimpleNamespace(name=kind), peek_name=lambda: name, read=lambda: content)


def _sprite(name: str) -> SimpleNamespace:
    return _object("Sprite", name, SimpleNamespace(image=Image.new("RGBA", (10, 10))))


def test_export_uses_plain_names(tmp_path: Path):
    objects = [
        _sprite("uiSlotBgLatest"),
        _sprite("uiStatMaxHealth"),
        _sprite("uiStatusBackground"),
        _object("Font", "Arcon-Regular", SimpleNamespace(m_FontData=b"font")),
    ]
    with PictureWriter() as pictures:
        missing = export_game_ui(objects, tmp_path / "ui", pictures)

    assert {path.name for path in (tmp_path / "ui").iterdir()} == {
        "slot-common.png",
        "stat-maxhealth.png",
        "font-text.otf",
    }
    assert set(missing) == ({*SPRITES} | {*FONTS}) - {"uiSlotBgLatest", "Arcon-Regular"}


def test_pictures_are_saved_once_unless_the_game_changed(tmp_path: Path):
    path = tmp_path / "icons" / "helmet.png"
    for replace, size in ((False, 1), (False, 2), (True, 3)):
        with PictureWriter(replace=replace) as pictures:
            if pictures.needs(path):
                pictures.save(Image.new("RGBA", (size, size)), path)
                assert not pictures.needs(path)

    assert Image.open(path).size == (3, 3)
    assert [found.name for found in path.parent.iterdir()] == ["helmet.png"]
