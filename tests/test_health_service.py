from concurrent.futures import CancelledError
from pathlib import Path

import pytest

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
    assert checks["application_version"].details == "0.1.0"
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
