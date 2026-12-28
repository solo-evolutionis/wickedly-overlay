from __future__ import annotations

import os
import shutil
import subprocess
import threading
import tomllib
from pathlib import Path
from typing import Callable


GIT_SECONDS = 120
MOST_CHANGES = 10
# The app has no window to type in, so Git must give up instead of asking for a password.
QUIET_GIT = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}


class AppUpdate:
    """Finds and installs a newer version of the app with Git."""

    def __init__(self, folder: Path, restart: Callable[[], None] | None = None) -> None:
        self._folder = folder
        self._restart = restart
        self._lock = threading.Lock()
        self._changes: list[str] = []
        self._is_checked = False
        self.error = ""

    def as_api_dict(self) -> dict[str, object]:
        return {
            "version": self._version(),
            "blocked": self._blocked(),
            "checked": self._is_checked,
            "changes": self._changes[:MOST_CHANGES],
            "newer": len(self._changes),
            "error": self.error,
            "restarts": self._restart is not None,
        }

    def check_in_background(self) -> None:
        threading.Thread(target=self.check, name="app-update", daemon=True).start()

    def check(self) -> None:
        with self._lock:
            if self._blocked():
                return
            try:
                self._git("fetch", "--quiet")
                self._changes = self._git("log", "--format=%s", "HEAD..@{upstream}").splitlines()
                self._is_checked = True
                self.error = ""
            except (OSError, subprocess.SubprocessError) as error:
                self.error = f"The app could not look for a new version. ({_reason(error)})"

    def install(self) -> None:
        """Take the newest version and start again. Raises ValueError when that is not possible."""
        with self._lock:
            if blocked := self._blocked():
                raise ValueError(blocked)
            try:
                self._git("fetch", "--quiet")
                self._git("merge", "--ff-only", "--quiet", "@{upstream}")
            except (OSError, subprocess.SubprocessError) as error:
                raise ValueError(f"The new version could not be installed. ({_reason(error)})") from error
            self._changes = []
            self.error = ""
        if self._restart:
            self._restart()

    def _version(self) -> str:
        project = tomllib.loads((self._folder / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        try:
            return f"{project['version']} ({self._git('log', '-1', '--format=%cs, %h')})"
        except (OSError, subprocess.SubprocessError):
            return project["version"]

    def _blocked(self) -> str:
        if shutil.which("git") is None:
            return "Git is not installed, so the app cannot update itself."
        try:
            if Path(self._git("rev-parse", "--show-toplevel")).resolve() != self._folder.resolve():
                return "This copy was not made with Git, so the app cannot update itself."
            self._git("rev-parse", "--abbrev-ref", "@{upstream}")
        except (OSError, subprocess.SubprocessError):
            return "This copy does not follow an online branch, so the app cannot update itself."
        if self._git("status", "--porcelain", "--untracked-files=no"):
            return "Files of the app were changed on this PC, so the app does not update itself."
        return ""

    def _git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments],
            cwd=self._folder,
            env={**os.environ, **QUIET_GIT, "GIT_SSH_COMMAND": f"{_ssh_command(self._folder)} -oBatchMode=yes"},
            capture_output=True,
            check=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=GIT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip()


def _ssh_command(folder: Path) -> str:
    """The SSH program that the player's Git uses, because that one has their key."""
    if command := os.environ.get("GIT_SSH_COMMAND"):
        return command
    setting = subprocess.run(
        ["git", "config", "--get", "core.sshCommand"],
        cwd=folder,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=GIT_SECONDS,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return setting.stdout.strip() or "ssh"


def _reason(error: Exception) -> str:
    lines = (getattr(error, "stderr", None) or str(error)).strip().splitlines()
    return lines[-1] if lines else "no reason given"
