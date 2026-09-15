"""Low-overhead scheduler for serialized search-run callbacks."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import timedelta
from threading import Condition, Lock, Thread


class SearchScheduler:
    """Schedule one callback at a time and apply interval changes without duplicate runs."""

    def __init__(
        self,
        interval: timedelta,
        run_callback: Callable[[], None],
        error_callback: Callable[[Exception], None],
    ) -> None:
        self._interval_seconds = _interval_seconds(interval)
        self._run_callback = run_callback
        self._error_callback = error_callback
        self._condition = Condition()
        self._stop_requested = False
        self._run_requested = False
        self._schedule_revision = 0
        self._run_lock = Lock()
        self._thread: Thread | None = None

    def start(self) -> None:
        """Start background waiting; the first automatic run occurs after one interval."""
        with self._condition:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_requested = False
            self._run_requested = False
            self._thread = Thread(target=self._loop, name="search-scheduler", daemon=True)
            self._thread.start()

    def request_run_now(self) -> None:
        """Wake the scheduler for one prompt run without interrupting an active run."""
        with self._condition:
            if self._stop_requested:
                return
            self._run_requested = True
            self._condition.notify_all()

    def update_interval(self, interval: timedelta) -> None:
        """Apply a persisted interval immediately without triggering a collection run."""
        seconds = _interval_seconds(interval)
        with self._condition:
            self._interval_seconds = seconds
            self._schedule_revision += 1
            self._condition.notify_all()

    def stop(self, timeout: float | None = None) -> None:
        """Stop waiting and join the worker after its current callback returns."""
        with self._condition:
            self._stop_requested = True
            self._run_requested = False
            self._condition.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if not thread.is_alive():
                with self._condition:
                    if self._thread is thread:
                        self._thread = None

    def _loop(self) -> None:
        while True:
            with self._condition:
                revision = self._schedule_revision
                deadline = time.monotonic() + self._interval_seconds
                while (
                    not self._stop_requested
                    and not self._run_requested
                    and revision == self._schedule_revision
                ):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._condition.wait(remaining)
                if self._stop_requested:
                    return
                if revision != self._schedule_revision and not self._run_requested:
                    continue
                self._run_requested = False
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


def _interval_seconds(interval: timedelta) -> float:
    if interval <= timedelta():
        raise ValueError("Search interval must be positive")
    return interval.total_seconds()
