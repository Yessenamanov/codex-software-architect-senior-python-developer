from pathlib import Path

from ai_laptop_hunter.application.health_service import HealthService, HealthStatus
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_health_service_reports_operational_initialized_database(tmp_path: Path) -> None:
    settings = load_settings(Path("config/default.toml"))
    connection = initialize_database(tmp_path / "data" / "app.sqlite3")
    try:
        report = HealthService(settings, connection).run()
    finally:
        connection.close()

    checks = {check.code: check for check in report.checks}
    assert report.operational is True
    assert checks["database_integrity"].status is HealthStatus.PASS
    assert checks["foreign_keys"].status is HealthStatus.PASS
    assert checks["migrations"].status is HealthStatus.PASS
    assert checks["database_write"].status is HealthStatus.PASS
    assert checks["olx_collection"].status is HealthStatus.WARNING
