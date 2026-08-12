from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from ai_laptop_hunter.presentation.background_tasks import BackgroundTaskRunner, TaskContext


def test_background_runner_delivers_progress_and_result_to_event_loop() -> None:
    application = QApplication.instance() or QApplication([])
    runner = BackgroundTaskRunner(maximum_threads=1)
    loop = QEventLoop()
    progress: list[tuple[int, str]] = []
    results: list[object] = []
    failures: list[str] = []

    def operation(context: TaskContext) -> object:
        context.report_progress(50, "half")
        return 42

    runner.start(
        operation,
        on_progress=lambda percent, message: progress.append((percent, message)),
        on_succeeded=results.append,
        on_failed=failures.append,
        on_finished=loop.quit,
    )
    QTimer.singleShot(2000, loop.quit)
    loop.exec()
    application.processEvents()

    assert progress == [(50, "half")]
    assert results == [42]
    assert failures == []
    assert runner.shutdown()
