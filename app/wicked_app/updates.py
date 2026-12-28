from __future__ import annotations

import threading
import traceback
from pathlib import Path
from typing import Any, Callable


POLL_SECONDS = 0.5
SaveState = tuple[tuple[str, int, int], ...]


class Updates:
    """Reads the game and its saves again when they change. One update runs at a time."""

    def __init__(
        self,
        *,
        outdated_game: Callable[[], object | None],
        newest_saves: Callable[[], list[Path]],
        read_game: Callable[[], Any],
        read_saves: Callable[[list[Path]], Any],
    ) -> None:
        self._outdated_game = outdated_game
        self._newest_saves = newest_saves
        self._read_game = read_game
        self._read_saves = read_saves
        self._work_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._tried_game: object | None = None
        self._tried_saves: SaveState = ()
        self._last_look: SaveState = ()
        self._chosen_saves: list[Path] | None = None
        self.version = 0
        self.task = ""
        self.progress = ""
        self.error = ""

    def as_api_dict(self) -> dict[str, object]:
        return {"version": self.version, "task": self.task, "progress": self.progress, "error": self.error, "following": self._thread is not None}

    def follow(self, saves: list[Path] | None) -> None:
        """Follow these saves. None follows the newest ones, an empty list follows nothing."""
        self._chosen_saves = saves

    def saves(self) -> list[Path]:
        return self._newest_saves() if self._chosen_saves is None else self._chosen_saves

    def run(self, task: str, work: Callable[[], Any]) -> Any:
        with self._work_lock:
            self.task = task
            try:
                result = work()
                self.error = ""
                self.version += 1
                return result
            finally:
                self.task = self.progress = ""

    def step(self) -> None:
        outdated = self._outdated_game()
        if outdated is not None and outdated != self._tried_game:
            self._tried_game = outdated
            self._try("game", self._read_game, "The game could not be read. The app still uses what it read before.")
            return
        saves = self.saves()
        state = _save_state(saves)
        is_settled = state == self._last_look  # the game can still be writing a file that changed since the last look
        self._last_look = state
        if state and is_settled and state != self._tried_saves:
            self._tried_saves = state
            self._try("save", lambda: self._read_saves(saves), "The newest save could not be read. The app tries again when the game saves.")

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="follow-game", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except OSError as error:  # a file can disappear between two looks
                print(f"Update check failed: {error}")
            self._stop.wait(POLL_SECONDS)

    def _try(self, task: str, work: Callable[[], Any], message: str) -> None:
        try:
            self.run(task, work)
        except Exception as error:  # the follower must stay alive when one update fails
            traceback.print_exc()
            self.error = f"{message} ({getattr(error, 'detail', error)})"


def _save_state(saves: list[Path]) -> SaveState:
    stats = [(path, path.stat()) for path in saves]
    return tuple((str(path), stat.st_mtime_ns, stat.st_size) for path, stat in stats)
