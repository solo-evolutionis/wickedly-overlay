from __future__ import annotations

import os
import re
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterable


PORTRAIT_PREFIX = "uiDialoguePortrait"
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
    "uiInventoryPanelSeperator": "separator",
    "uiInventoryItemExceptionalUniqueTop": "perfect-frame",
    "uiHudNotificationBackTextureGoldRim": "perfect-ribbon",
    "uiInventoryHighlightSlot04": "perfect-slot",
}
FONTS = {
    "friz-quadrata-std-medium": "font-display",
    "friz-quadrata-std-bold-587034a220f9f": "font-display-bold",
    "Arcon-Regular": "font-text",
}
SHOP_PICTURE = re.compile(r"ui(?P<merchant>[A-Z][a-z]+)Tier2")
LARGEST_PICTURE = (320, 320)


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

    def save(self, image: Any, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._paths.add(path)
        self._saves.append(self._pool.submit(_save_picture, image, path))


def _save_picture(image: Any, path: Path) -> None:
    unfinished = path.with_suffix(".part")
    image.save(unfinished, format="PNG")
    unfinished.replace(path)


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
            image = obj.read().image
            if served_name.startswith(("portrait-", "shop-")):
                image.thumbnail(LARGEST_PICTURE)
            pictures.save(image, picture)
        elif kind == "Font":
            (output_root / f"{served_name}.otf").write_bytes(bytes(obj.read().m_FontData))
        missing.discard(name)
    return sorted(missing)


def _served_name(name: str) -> str | None:
    if name.startswith(PORTRAIT_PREFIX):
        return f"portrait-{name.removeprefix(PORTRAIT_PREFIX).lower()}"
    if name.startswith(STAT_PREFIX) and name[len(STAT_PREFIX) : len(STAT_PREFIX) + 1].isupper():
        return f"stat-{name.removeprefix(STAT_PREFIX).lower()}"
    if found := SHOP_PICTURE.fullmatch(name):
        return f"shop-{found['merchant'].lower()}"
    return SPRITES.get(name)
