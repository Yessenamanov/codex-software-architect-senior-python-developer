"""Low-overhead scheduler for serialized search-run callbacks."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from threading import Event, Lock, Thread


class SearchScheduler:
    """Schedule one callback at a time without knowing its implementation details."""

    def __init__(
        self,
        interval: timedelta,
        run_callback: Callable[[], None],
        error_callback: Callable[[Exception], None],
    ) -> None:
        if interval <= timedelta():
            raise ValueError("Search interval must be positive")
        self._interval_seconds = interval.total_seconds()
        self._run_callback = run_callback
        self._error_callback = error_callback
        self._stop_requested = Event()
        self._run_requested = Event()
        self._run_lock = Lock()
        self._thread: Thread | None = None

    def start(self) -> None:
        """Start background waiting; the first automatic run occurs after one interval."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_requested.clear()
        self._thread = Thread(target=self._loop, name="search-scheduler", daemon=True)
        self._thread.start()

    def request_run_now(self) -> None:
        """Wake the scheduler for one prompt run without interrupting an active run."""
        self._run_requested.set()

    def stop(self, timeout: float | None = None) -> None:
        """Stop waiting and join the worker after its current callback returns."""
        self._stop_requested.set()
        self._run_requested.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop_requested.is_set():
            triggered = self._run_requested.wait(self._interval_seconds)
            self._run_requested.clear()
            if self._stop_requested.is_set():
                return
            if triggered or not self._stop_requested.is_set():
                self._run_once()

    def _run_once(self) -> None:
        if not self._run_lock.acquire(blocking=False):
            return
        try:
            self._run_callback()
        except Exception as error:
            self._error_callback(error)
        finally:
            self._run_lock.release()
