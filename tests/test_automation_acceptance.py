from concurrent.futures import CancelledError

import pytest

from ai_laptop_hunter.application.automation_acceptance import (
    OfflineAutomationAcceptanceService,
)


def test_offline_automation_acceptance_verifies_repetition_and_price_change() -> None:
    progress: list[tuple[int, str]] = []

    report = OfflineAutomationAcceptanceService().run(
        unchanged_runs=100,
        progress_callback=lambda percent, message: progress.append((percent, message)),
    )

    assert report.runs_completed == 102
    assert report.listings == 1
    assert report.snapshots == 2
    assert report.price_changes == 1
    assert progress[0][0] == 0
    assert progress[-1] == (100, "Автономная проверка завершена")


def test_offline_automation_acceptance_honours_cancellation() -> None:
    with pytest.raises(CancelledError):
        OfflineAutomationAcceptanceService().run(
            unchanged_runs=10,
            cancellation_requested=lambda: True,
        )
