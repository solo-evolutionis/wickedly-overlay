"""Starts the app without a console window, and starts it again after an update."""

import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path


FOLDER = Path(__file__).resolve().parent
LOG = FOLDER / "data" / "app.log"
PYTHON = FOLDER / ".venv" / "Scripts" / "python.exe"
RESTART_CODE = 75
ERROR_ICON = 0x10


def run(*command: str) -> int:
    with LOG.open("a", encoding="utf-8") as log:
        return subprocess.run(
            command,
            cwd=FOLDER,
            env={**os.environ, "WICKED_APP_RESTARTS": "1", "UV_PYTHON_PREFERENCE": "managed", "PYTHONUTF8": "1"},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).returncode


def start() -> int:
    if uv := shutil.which("uv"):  # an update can need other packages
        # Without its own Python named here, and with other uv settings on this PC, uv can rebuild the folder that this program runs from.
        run(uv, "sync", "--frozen", "--no-dev", "--inexact", "--python", str(PYTHON))
    return run(str(PYTHON), "scripts/run.py", "--open", *sys.argv[1:])


LOG.parent.mkdir(exist_ok=True)
try:
    LOG.unlink(missing_ok=True)
except OSError:
    pass  # the app already runs, and this start only shows its window
while (exit_code := start()) == RESTART_CODE:
    pass
if exit_code:
    ctypes.windll.user32.MessageBoxW(None, f"Wickedly Overlay stopped with an error. The details are in:\n{LOG}", "Wickedly Overlay", ERROR_ICON)
