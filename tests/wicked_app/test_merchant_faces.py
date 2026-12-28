from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from app.wicked_app.game_ui import PictureWriter, export_merchant_faces
from app.wicked_app.player_items import merchant_pictures


SPRITES = {
    1: ("vendorSmithyPortreitMapIcon", "red"),
    2: ("vendorSmithyMapIcon", "white"),
    3: ("watchDogExplosive", "black"),
    4: ("vendorWatcherPortreitMapIcon", "green"),
    5: ("vendorFinleyPortreitMapIcon", "blue"),
    6: ("vendorTailorPortraitMapIcon", "yellow"),
    7: ("uiDialoguePortraitSeneschal", "purple"),
    8: ("uiDialoguePortraitFilmore", "black"),
}


def _marker(icon: int = 0, badge: int = 0) -> dict[str, object]:
    return {"OverrideMarkerIcon": {"m_PathID": icon}, "OverrideMarkerBadge": {"m_PathID": badge}}


def _activity(name: str, marker: dict[str, object], *more: dict[str, object]) -> dict[str, object]:
    return {"m_Name": name, "MapMarker": marker, "AdditionalMapMarkers": list(more)}


def _sprite(name: str, colour: str) -> SimpleNamespace:
    return SimpleNamespace(
        type=SimpleNamespace(name="Sprite"),
        peek_name=lambda: name,
        read=lambda: SimpleNamespace(image=Image.new("RGB", (400, 800), colour)),
    )


def test_each_merchant_gets_the_face_from_the_map_of_the_game(tmp_path: Path):
    activities = [
        _activity("filmoreLevel1RestockActivity", _marker()),
        _activity("filmoreVendorLevel1", _marker(1, 2)),
        _activity("watcherLevel1RestockActivity", _marker(3), _marker(4)),
        _activity("finleyRestockActivity", _marker()),
        _activity("finleyWestDamActivity", _marker(5)),
        _activity("miraAndMeriLevel1RestockActivity", _marker()),
        _activity("miraAndMeriVendorLevel1", _marker(6)),
        _activity("seneschalLevel1RestockActivity", _marker()),
        _activity("dolanLevel1RestockActivity", _marker()),
        _activity("filmoreishVendorLevel1", _marker(5)),
    ]
    objects = {number: _sprite(*sprite) for number, sprite in SPRITES.items()}

    with PictureWriter() as pictures:
        export_merchant_faces(activities, objects, tmp_path, pictures)

    found = merchant_pictures(tmp_path, ["Filmore", "Watcher", "Finley", "Mira and Meri", "Seneschal", "Dolan"])
    faces = {merchant: Image.open(tmp_path / Path(picture).name) for merchant, picture in found.items()}
    assert {merchant: face.getpixel((0, 0)) for merchant, face in faces.items()} == {
        "Filmore": (255, 0, 0),
        "Watcher": (0, 128, 0),
        "Finley": (0, 0, 255),
        "Mira and Meri": (255, 255, 0),
        "Seneschal": (128, 0, 128),
    }
    assert faces["Filmore"].size == (160, 320)
