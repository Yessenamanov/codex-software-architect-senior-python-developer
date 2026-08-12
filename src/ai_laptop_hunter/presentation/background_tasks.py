"""Reusable Qt thread-pool boundary for cancellable presentation tasks."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass
from threading import Event

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot


class TaskSignals(QObject):
    started = Signal()
    progress = Signal(int, str)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    finished = Signal()


class TaskContext:
    def __init__(self, cancellation: Event, signals: TaskSignals) -> None:
        self._cancellation = cancellation
        self._signals = signals

    def report_progress(self, percent: int, message: str) -> None:
        if not 0 <= percent <= 100:
            raise ValueError("Progress must be between 0 and 100")
        self.raise_if_cancelled()
        self._signals.progress.emit(percent, message)

    def cancellation_requested(self) -> bool:
        return self._cancellation.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancellation_requested():
            raise CancelledError


class _Worker(QRunnable):
    def __init__(self, operation: Callable[[TaskContext], object]) -> None:
        super().__init__()
        self.signals = TaskSignals()
        self._cancellation = Event()
        self._operation = operation

    def cancel(self) -> None:
        self._cancellation.set()

    @Slot()
    def run(self) -> None:
        self.signals.started.emit()
        context = TaskContext(self._cancellation, self.signals)
        try:
            context.raise_if_cancelled()
            result = self._operation(context)
            context.raise_if_cancelled()
        except CancelledError:
            self.signals.cancelled.emit()
        except Exception as error:  # Worker boundary must return failures to the UI thread.
            self.signals.failed.emit(str(error))
        else:
            self.signals.succeeded.emit(result)
        finally:
            self.signals.finished.emit()


@dataclass(frozen=True, slots=True)
class TaskHandle:
    signals: TaskSignals
    _cancel: Callable[[], None]

    def cancel(self) -> None:
        self._cancel()


class BackgroundTaskRunner(QObject):
    """Own a bounded pool and keep workers alive until their terminal signal."""

    def __init__(self, parent: QObject | None = None, maximum_threads: int = 1) -> None:
        super().__init__(parent)
        if maximum_threads <= 0:
            raise ValueError("maximum_threads must be positive")
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(maximum_threads)
        self._active: dict[int, tuple[_Worker, TaskHandle]] = {}

    def start(
        self,
        operation: Callable[[TaskContext], object],
        *,
        on_progress: Callable[[int, str], None] | None = None,
        on_succeeded: Callable[[object], None] | None = None,
        on_failed: Callable[[str], None] | None = None,
        on_cancelled: Callable[[], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> TaskHandle:
        worker = _Worker(operation)
        handle = TaskHandle(worker.signals, worker.cancel)
        key = id(worker)
        self._active[key] = (worker, handle)
        if on_progress is not None:
            worker.signals.progress.connect(on_progress)
        if on_succeeded is not None:
            worker.signals.succeeded.connect(on_succeeded)
        if on_failed is not None:
            worker.signals.failed.connect(on_failed)
        if on_cancelled is not None:
            worker.signals.cancelled.connect(on_cancelled)
        if on_finished is not None:
            worker.signals.finished.connect(on_finished)
        worker.signals.finished.connect(lambda: self._active.pop(key, None))
        self._pool.start(worker)
        return handle

    def shutdown(self, timeout_ms: int = 5000) -> bool:
        for _, handle in tuple(self._active.values()):
            handle.cancel()
        self._pool.clear()
        return self._pool.waitForDone(timeout_ms)
