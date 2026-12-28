from __future__ import annotations

import csv
from pathlib import Path
from statistics import mean, median


SETTLE_SECONDS = 1.0
LARGEST_LOSS = 0.03
PRESENT_START = "42"  # the event of Microsoft-Windows-DXGI when a program hands over a frame
CLOCK_START = 116_444_736_000_000_000  # 1 January 1970 on the Windows clock, which counts 100 ns steps


def read_frames(path: Path, process_id: int) -> list[float]:
    """The time of each frame of one program, from a recording that tracerpt changed to CSV."""
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as source:
        return sorted(
            (int(row["Clock-Time"]) - CLOCK_START) / 10_000_000
            for row in csv.DictReader(source, skipinitialspace=True)
            if row["Event ID"] == PRESENT_START and int(row["PID"], 16) == process_id
        )


def _slowest_fps(gaps: list[float]) -> float:
    return 1 / mean(sorted(gaps)[-max(1, len(gaps) // 100) :])


def compare(frames: list[float], blocks: list[tuple[bool, float, float]]) -> dict[str, dict[str, object]]:
    """Blocks are (overlay shown, start, end). The first second of a block is left out."""
    result = {}
    for shown, name in ((False, "without"), (True, "with")):
        rates, slowest = [], []
        for _, start, end in (block for block in blocks if block[0] == shown):
            found = [frame for frame in frames if start + SETTLE_SECONDS <= frame < end]
            gaps = [later - earlier for earlier, later in zip(found, found[1:])]
            if gaps:
                rates.append(len(gaps) / sum(gaps))
                slowest.append(_slowest_fps(gaps))
        if not rates:
            raise ValueError(f"No frames were recorded {name} the overlay")
        result[name] = {
            "fps": round(mean(rates), 1),
            "blocks": [round(rate, 1) for rate in rates],
            "slowest1PercentFps": round(median(slowest), 1),
            "slowestBlocks": [round(rate, 1) for rate in slowest],
        }
    return result


def is_fast_enough(result: dict[str, dict[str, object]]) -> bool:
    """The slowest frames differ a lot between blocks, so they only have to stay in the range of the game without the card."""
    without, shown = result["without"], result["with"]
    return shown["fps"] >= without["fps"] * (1 - LARGEST_LOSS) and shown["slowest1PercentFps"] >= min(without["slowestBlocks"])
