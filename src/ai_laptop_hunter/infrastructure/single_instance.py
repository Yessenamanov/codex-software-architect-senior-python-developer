"""Process-lifetime lock that prevents concurrent access to the local application state."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QLockFile


class SingleInstanceGuard:
    """Use Qt's crash-aware lock file without relying on a persistent application flag."""

    def __init__(self, lock_path: Path) -> None:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = QLockFile(str(lock_path))
        self._acquired = False

    def try_acquire(self) -> bool:
        if self._acquired:
            return True
        self._acquired = self._lock.tryLock(0)
        return self._acquired

    def release(self) -> None:
        if self._acquired:
            self._lock.unlock()
            self._acquired = False

    def __enter__(self) -> SingleInstanceGuard:
        if not self.try_acquire():
            raise RuntimeError("Another application instance owns the lock")
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
