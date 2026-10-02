from concurrent.futures import CancelledError
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_laptop_hunter.application.analysis_worker import AnalysisWorkerSnapshot
from ai_laptop_hunter.application.health_service import HealthService, HealthStatus
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_health_service_reports_operational_initialized_database(tmp_path: Path) -> None:
    settings = load_settings(Path("config/default.toml"))
    connection = initialize_database(tmp_path / "data" / "app.sqlite3")
    try:
        report = HealthService(settings, tmp_path / "data" / "app.sqlite3").run()
    finally:
        connection.close()

    checks = {check.code: check for check in report.checks}
    assert report.operational is True
    assert checks["database_integrity"].status is HealthStatus.PASS
    assert checks["application_version"].details == "0.2.1"
    assert checks["foreign_keys"].status is HealthStatus.PASS
    assert checks["migrations"].status is HealthStatus.PASS
    assert checks["database_write"].status is HealthStatus.PASS
    assert checks["olx_collection"].status is HealthStatus.WARNING
    assert checks["source_retention"].status is HealthStatus.WARNING
    assert checks["chrome_collector"].status is HealthStatus.WARNING
    assert checks["analysis_worker"].status is HealthStatus.WARNING


def test_health_service_reports_progress_and_honours_cancellation(tmp_path: Path) -> None:
    settings = load_settings(Path("config/default.toml"))
    database_path = tmp_path / "data" / "app.sqlite3"
    connection = initialize_database(database_path)
    connection.close()
    progress: list[tuple[int, str]] = []

    report = HealthService(settings, database_path).run(
        progress_callback=lambda percent, message: progress.append((percent, message))
    )

    assert report.operational is True
    assert progress[0][0] == 0
    assert progress[-1] == (100, "Самодиагностика завершена")

    with pytest.raises(CancelledError):
        HealthService(settings, database_path).run(cancellation_requested=lambda: True)


@pytest.mark.parametrize("error", ["OCR inference timed out", None])
def test_retrying_analysis_reports_warning_and_only_available_reason(error: str | None) -> None:
    base = load_settings(Path("config/default.toml"))
    settings = replace(base, analysis_worker=replace(base.analysis_worker, enabled=True))
    retry_at = datetime(2026, 10, 2, 12, tzinfo=UTC)
    snapshot = AnalysisWorkerSnapshot(
        state="retrying",
        enabled=True,
        processed_count=3,
        failed_count=2,
        current_listing_id=None,
        last_error=error,
        retrying_count=1,
        next_retry_at=retry_at,
    )
    check = HealthService(settings, analysis_status=lambda: snapshot)._analysis_worker_state()
    assert check.status is HealthStatus.WARNING
    assert "обработано: 3" in check.details
    assert "ошибок попыток: 2" in check.details
    assert "ожидают повтора: 1" in check.details
    assert retry_at.isoformat(timespec="seconds") in check.details
    if error is None:
        assert "Причина недоступна" in check.details
        assert "распознавания" not in check.details
    else:
        assert "Превышено время распознавания" in check.details


def test_analysis_error_projection_never_exposes_arbitrary_payload() -> None:
    base = load_settings(Path("config/default.toml"))
    settings = replace(base, analysis_worker=replace(base.analysis_worker, enabled=True))
    snapshot = AnalysisWorkerSnapshot(
        state="failed",
        enabled=True,
        processed_count=3,
        failed_count=1,
        current_listing_id=None,
        last_error="private token=sensitive URL https://private.example",
    )
    check = HealthService(settings, analysis_status=lambda: snapshot)._analysis_worker_state()
    assert check.status is HealthStatus.FAIL
    assert "Подробности ошибки скрыты" in check.details
    assert "sensitive" not in check.details
    assert "https://" not in check.details


def test_retained_terminal_analysis_failures_are_visible_even_when_worker_idle() -> None:
    base = load_settings(Path("config/default.toml"))
    settings = replace(base, analysis_worker=replace(base.analysis_worker, enabled=True))
    snapshot = AnalysisWorkerSnapshot(
        state="idle",
        enabled=True,
        processed_count=3,
        failed_count=0,
        current_listing_id=None,
        last_error="OCR inference timed out",
        terminal_failed_count=1,
    )
    check = HealthService(settings, analysis_status=lambda: snapshot)._analysis_worker_state()
    assert check.status is HealthStatus.WARNING
    assert "не выполнено после всех попыток: 1" in check.details
    assert "Следующий повтор:" not in check.details
