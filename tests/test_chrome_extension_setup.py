from pathlib import Path

import pytest

from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.domain.errors import ExternalServiceError


def test_setup_opens_installed_chrome_and_packaged_extension(tmp_path: Path) -> None:
    chrome = tmp_path / "program-files" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    extension = tmp_path / "chrome-extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    launched: list[tuple[str, ...]] = []
    setup = ChromeExtensionSetup(
        extension,
        environment={"PROGRAMFILES": str(tmp_path / "program-files")},
        launcher=launched.append,
    )

    setup.open_extensions_page()
    setup.open_extension_directory()

    status = setup.status()
    assert status.chrome_installed is True
    assert status.extension_package_ready is True
    assert launched[0] == (str(chrome), "chrome://extensions/")
    assert launched[1] == ("explorer.exe", str(extension.resolve()))


def test_setup_reports_missing_chrome_and_extension(tmp_path: Path) -> None:
    setup = ChromeExtensionSetup(tmp_path / "missing", environment={}, launcher=lambda _: None)

    status = setup.status()
    assert status.chrome_installed is False
    assert status.extension_package_ready is False
    with pytest.raises(ExternalServiceError, match="Chrome"):
        setup.open_extensions_page()
    with pytest.raises(ExternalServiceError, match="Папка"):
        setup.open_extension_directory()
