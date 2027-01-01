from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw


SMOOTH = 8  # draw larger and shrink, so the signs have soft edges
SHAPES = json.loads((Path(__file__).parent / "web" / "marks.json").read_text(encoding="utf-8"))  # web/marks.js draws the same shapes
COLOURS, SIZES, SIGNS, MARKS = (SHAPES[part] for part in ("colours", "sizes", "signs", "marks"))


@lru_cache(maxsize=32)
def slot_mark(mark: str, width: int, height: int) -> Image.Image:
    """The mark for one slot, as large as the slot. All its sizes are parts of the width."""
    colour, sign = COLOURS[MARKS[mark]["colour"]], MARKS[mark]["sign"]
    unit = width * SMOOTH
    picture = Image.new("RGBA", (unit, height * SMOOTH))
    draw = ImageDraw.Draw(picture)
    inset, arm, plate = (size * unit for size in (SIZES["inset"] + SIZES["line"] / 2, SIZES["arm"], SIZES["plate"]))
    half_line = SIZES["line"] * unit / 2
    lines = _frame(MARKS[mark]["frame"], unit, picture.height, inset, arm, plate)
    _draw_lines(draw, lines, half_line + SIZES["edge"] * unit, COLOURS["dark"])
    if sign:
        draw.rectangle((inset, inset, inset + plate, inset + plate), fill=COLOURS["dark"])
    _draw_lines(draw, lines, half_line, colour)
    if sign:
        _draw_sign(draw, inset + (plate + half_line) / 2, SIZES["sign"] * unit, colour, SIGNS[sign])
    return picture.resize((width, height), Image.Resampling.LANCZOS)


def _frame(frame: str, width: float, height: float, inset: float, arm: float, plate: float) -> list[list[tuple[float, float]]]:
    left = top = inset
    right, bottom = width - inset, height - inset
    if frame == "closed":  # open at the right bottom, where the game shows the level and the number
        return [[(right, height * SIZES["freeDown"]), (right, top), (left, top), (left, bottom), (width * SIZES["freeAcross"], bottom)]]
    if frame == "corners":
        return [
            [(left, top + plate), (left, top), (left + plate, top)],
            [(right - arm, top), (right, top), (right, top + arm)],
            [(left, bottom - arm), (left, bottom), (left + arm, bottom)],
        ]
    return [[(left + arm / 2, top), (left, top), (left, bottom), (left + arm / 2, bottom)]]


def _draw_lines(draw: ImageDraw.ImageDraw, lines: list[list[tuple[float, float]]], half: float, colour: str) -> None:
    for line in lines:
        for (x1, y1), (x2, y2) in zip(line, line[1:]):
            draw.rectangle((min(x1, x2) - half, min(y1, y2) - half, max(x1, x2) + half, max(y1, y2) + half), fill=colour)


def _draw_sign(draw: ImageDraw.ImageDraw, middle: float, size: float, colour: str, sign: dict[str, Any]) -> None:
    for points, ink in ((sign["points"], colour), (sign["cut"], COLOURS["dark"])):
        if points:
            draw.polygon([(middle + (x - 0.5) * size, middle + (y - 0.5) * size) for x, y in points], fill=ink)
