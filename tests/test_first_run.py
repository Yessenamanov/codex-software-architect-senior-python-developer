from pathlib import Path

import pytest

from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.first_run import FirstRunService
from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


class ConfiguredTelegram:
    def is_configured(self) -> bool:
        return True


def test_first_run_uses_real_local_checks_and_persists_completion(tmp_path: Path) -> None:
    database_path = tmp_path / "data" / "app.sqlite3"
    connection = initialize_database(database_path)
    backup = BackupService(
        database_path=database_path,
        backup_directory=tmp_path / "backups",
        retention_count=3,
        active_connection=connection,
    )
    backup.create()
    chrome = tmp_path / "programs" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    extension = tmp_path / "extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    service = FirstRunService(
        connection,
        ChromeExtensionSetup(extension, environment={"PROGRAMFILES": str(tmp_path / "programs")}),
        backup,
        ConfiguredTelegram(),
        None,
        olx_mode_enabled=False,
    )

    status = service.status()
    service.mark_completed()

    assert status.local_ready is True
    assert status.local_steps_done == 4
    assert status.olx_mode_enabled is False
    assert service.is_completed() is True
    connection.close()


def test_first_run_cannot_be_marked_complete_with_missing_steps(tmp_path: Path) -> None:
    database_path = tmp_path / "app.sqlite3"
    connection = initialize_database(database_path)
    service = FirstRunService(
        connection,
        ChromeExtensionSetup(tmp_path / "missing", environment={}),
        BackupService(
            database_path=database_path,
            backup_directory=tmp_path / "backups",
            retention_count=3,
            active_connection=connection,
        ),
        None,
        None,
        olx_mode_enabled=False,
    )

    with pytest.raises(ConfigurationError, match="четыре локальных шага"):
        service.mark_completed()

    assert service.is_completed() is False
    connection.close()
