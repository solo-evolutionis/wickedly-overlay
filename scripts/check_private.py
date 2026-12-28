"""Refuse files that do not belong in Git: game files, saves, pictures of the game and personal details."""
import re
import subprocess
import sys
from pathlib import Path


PRIVATE_NAMES = re.compile(
    r"\.(cerimal|bak\d*|bundle|bin|assets|ress|dll|dat|sqlite3?|db|log|otf|ttf|woff2?|wav|ogg|mp3)$|(^|/)data/", re.IGNORECASE
)
PICTURES = re.compile(r"\.(png|jpe?g|webp|gif|ico)$", re.IGNORECASE)
OWN_PICTURES = re.compile(r"^docs/|^app/wicked_app/app\.ico$")
PRIVATE_TEXT = {
    "a Steam ID": re.compile(r"7656119(?!0{10})\d{10}"),
    "a folder of a Windows user": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+\w", re.IGNORECASE),
}
MOST_BYTES = 1_000_000


def problems(name: str, content: bytes) -> list[str]:
    found = []
    if PRIVATE_NAMES.search(name) or PICTURES.search(name) and OWN_PICTURES.search(name) is None:
        found.append(f"{name}: this kind of file stays on your PC")
    if len(content) > MOST_BYTES:
        found.append(f"{name}: larger than {MOST_BYTES:,} bytes")
    text = content.decode("utf-8", errors="ignore")
    found.extend(f"{name}: contains {what}" for what, pattern in PRIVATE_TEXT.items() if pattern.search(text))
    return found


if __name__ == "__main__":
    files = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    found = [problem for name in files.split("\0") if name for problem in problems(name, Path(name).read_bytes())]
    print("\n".join(found) or "No private files found.")
    sys.exit(bool(found))
