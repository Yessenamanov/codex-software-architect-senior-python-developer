"""Open the installed Chrome extension setup surfaces without manual path hunting."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ai_laptop_hunter.domain.errors import ExternalServiceError

LaunchCommand = Callable[[tuple[str, ...]], None]


@dataclass(frozen=True, slots=True)
class ChromeSetupStatus:
    chrome_installed: bool
    extension_package_ready: bool


class ChromeExtensionSetup:
    """Locate Chrome and expose the two setup actions used by the desktop UI."""

    def __init__(
        self,
        extension_directory: Path,
        *,
        environment: Mapping[str, str] | None = None,
        launcher: LaunchCommand | None = None,
    ) -> None:
        self._extension_directory = extension_directory
        self._environment = os.environ if environment is None else environment
        self._launcher = launcher or _launch

    @property
    def extension_directory(self) -> Path:
        return self._extension_directory

    def status(self) -> ChromeSetupStatus:
        return ChromeSetupStatus(
            chrome_installed=_find_chrome(self._environment) is not None,
            extension_package_ready=(self._extension_directory / "manifest.json").is_file(),
        )

    def open_extensions_page(self) -> None:
        chrome = _find_chrome(self._environment)
        if chrome is None:
            raise ExternalServiceError("Google Chrome не найден на этом компьютере")
        self._launcher((str(chrome), "chrome://extensions/"))

    def open_extension_directory(self) -> None:
        if not (self._extension_directory / "manifest.json").is_file():
            raise ExternalServiceError("Папка готового расширения не найдена")
        self._launcher(("explorer.exe", str(self._extension_directory.resolve())))


def _find_chrome(environment: Mapping[str, str]) -> Path | None:
    relative = Path("Google") / "Chrome" / "Application" / "chrome.exe"
    roots = (
        environment.get("PROGRAMFILES", "").strip(),
        environment.get("PROGRAMFILES(X86)", "").strip(),
        environment.get("LOCALAPPDATA", "").strip(),
    )
    candidates = (Path(root) / relative for root in roots if root)
    return next((path for path in candidates if path.is_file()), None)


def _launch(command: tuple[str, ...]) -> None:
    try:
        subprocess.Popen(command, close_fds=True)  # noqa: S603 - fixed executable candidates
    except OSError as error:
        raise ExternalServiceError("Не удалось открыть окно настройки расширения") from error
