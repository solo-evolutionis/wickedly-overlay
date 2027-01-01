from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable

from PIL.PngImagePlugin import PngInfo

from .merchants import RESTOCK_NAME, readable_name


DIALOGUE_PORTRAIT_PREFIX = "uiDialoguePortrait"
MAP_FACE = re.compile(r"Portr(?:ei|ai)tMapIcon$")  # the game itself spells it "Portreit"
STAT_PREFIX = "uiStat"
SPRITES = {
    "uiStandarditemPanelBg 1": "panel-common",
    "uiStamndarditemPanelBgTop 1": "panel-common-top",
    "uiMagicalitemPanelBg06": "panel-magical",
    "uiMagicalitemPanelBgTop04": "panel-magical-top",
    "uiPlagueditemPanelBg07": "panel-plagued",
    "uiPlaugeditemPanelBgTop03": "panel-plagued-top",
    "uiUniqueitemPanelBg 1": "panel-legendary",
    "uiUniqueitemPanelBgTop06": "panel-legendary-top",
    "uiSlotBgLatest": "slot-common",
    "uiRarityMagicalSlotBg": "slot-magical",
    "uiRarityPlaguedSlotBg": "slot-plagued",
    "uiRarityUniquedSlotBg": "slot-legendary",
    "uiButtonHighlightTexture01": "tab-selected",
    "uiInventoryItemExceptionalUniqueTop": "perfect-frame",
    "uiHudNotificationBackTextureGoldRim": "perfect-ribbon",
    "uiInventoryHighlightSlot04": "perfect-slot",
}
FONTS = {
    "friz-quadrata-std-medium": "font-display",
    "friz-quadrata-std-bold-587034a220f9f": "font-display-bold",
    "Arcon-Regular": "font-text",
}
LARGEST_FACE = (320, 320)
LARGEST_ACTIVITY_PICTURE = (160, 160)
PLACE_IN_CANVAS = "place"  # in the PNG file: left, top, and the size of the whole picture with the clear part around it
TRIES_TO_REPLACE = 20


class PictureWriter:
    """Saves pictures on other threads, because packing a PNG takes longer than reading it from the game."""

    def __init__(self, *, replace: bool = False) -> None:
        self._replace = replace
        self._paths: set[Path] = set()
        self._saves: list[Future[None]] = []
        self._pool = ThreadPoolExecutor(max_workers=min(6, max(1, (os.cpu_count() or 2) - 2)))

    def __enter__(self) -> PictureWriter:
        return self

    def __exit__(self, error_type: object, *_: object) -> None:
        self._pool.shutdown(cancel_futures=error_type is not None)
        if error_type is None:
            for save in self._saves:
                save.result()

    def needs(self, path: Path) -> bool:
        return path not in self._paths and (self._replace or not path.exists())

    def save(self, image: Any, path: Path, place: list[int] | None = None) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._paths.add(path)
        self._saves.append(self._pool.submit(_save_picture, image, path, place))


def _save_picture(image: Any, path: Path, place: list[int] | None) -> None:
    unfinished = path.with_suffix(".part")
    details = PngInfo()
    if place:
        details.add_text(PLACE_IN_CANVAS, json.dumps(place))
    image.save(unfinished, format="PNG", pnginfo=details)
    for tries_left in reversed(range(TRIES_TO_REPLACE)):
        try:
            unfinished.replace(path)
            return
        except PermissionError:  # a page of the app shows the old picture at this moment
            if tries_left == 0:
                raise
            time.sleep(0.1)


def export_game_ui(objects: Iterable[Any], output_root: Path, pictures: PictureWriter) -> list[str]:
    missing = {*SPRITES, *FONTS}
    output_root.mkdir(parents=True, exist_ok=True)
    for obj in objects:
        kind = str(obj.type.name)
        if kind not in {"Sprite", "Font"}:
            continue
        name = obj.peek_name() or ""
        served_name = _served_name(name) if kind == "Sprite" else FONTS.get(name)
        if served_name is None:
            continue
        picture = output_root / f"{served_name}.png"
        if kind == "Sprite" and pictures.needs(picture):
            pictures.save(obj.read().image, picture)
        elif kind == "Font":
            (output_root / f"{served_name}.otf").write_bytes(bytes(obj.read().m_FontData))
        missing.discard(name)
    return sorted(missing)


def export_merchant_faces(
    activities: Iterable[dict[str, Any]], object_by_path_id: dict[int, Any], output_root: Path, pictures: PictureWriter
) -> None:
    """The game shows the face of a merchant on its map. The activities of that merchant hold the link."""
    markers = {
        str(activity["m_Name"]): [activity.get("MapMarker") or {}, *(activity.get("AdditionalMapMarkers") or [])]
        for activity in activities
    }
    portraits = {
        obj.peek_name(): obj for obj in object_by_path_id.values() if str(obj.type.name) == "Sprite"
    }
    for merchant in {found["merchant"] for name in markers if (found := RESTOCK_NAME.fullmatch(name))}:
        belongs_to_merchant = re.compile(rf"{merchant}[A-Z]\w*")
        icons = [
            object_by_path_id.get((marker.get("OverrideMarkerIcon") or {}).get("m_PathID"))
            for name in sorted(markers)
            if belongs_to_merchant.fullmatch(name)
            for marker in markers[name]
        ]
        faces = [icon for icon in icons if icon is not None and MAP_FACE.search(icon.peek_name() or "")]
        # The Seneschal is not on the map, but does have a portrait for dialogues.
        face = faces[0] if faces else portraits.get(f"{DIALOGUE_PORTRAIT_PREFIX}{merchant[0].upper()}{merchant[1:]}")
        picture = output_root / face_file_name(readable_name(merchant))
        if face is not None:
            _save_small(face, picture, LARGEST_FACE, pictures)


def export_activity_picture(sprite: Any, output_root: Path, pictures: PictureWriter) -> str:
    picture = output_root / f"activity-{sprite.peek_name()}.png"
    _save_small(sprite, picture, LARGEST_ACTIVITY_PICTURE, pictures)
    return f"assets/ui/{picture.name}"


def _save_small(sprite: Any, picture: Path, largest: tuple[int, int], pictures: PictureWriter) -> None:
    if pictures.needs(picture):
        image = sprite.read().image
        image.thumbnail(largest)
        pictures.save(image, picture)


def face_file_name(merchant: str) -> str:
    return f"face-{merchant.lower().replace(' ', '-')}.png"


def _served_name(name: str) -> str | None:
    if name.startswith(STAT_PREFIX) and name[len(STAT_PREFIX) : len(STAT_PREFIX) + 1].isupper():
        return f"stat-{name.removeprefix(STAT_PREFIX).lower()}"
    return SPRITES.get(name)
