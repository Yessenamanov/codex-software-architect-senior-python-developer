"""Validate the basic identity and PE structure of an unsigned development installer."""

from __future__ import annotations

import re
import sys
from pathlib import Path


def installer_errors(path: Path, version: str) -> tuple[str, ...]:
    errors: list[str] = []
    expected_name = f"ai-laptop-hunter-setup-{version}-windows-x64.exe"
    if path.name != expected_name:
        errors.append(f"unexpected installer filename: {path.name}")
    if not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", version):
        errors.append(f"invalid application version: {version}")
    if not path.is_file():
        errors.append("installer does not exist")
        return tuple(errors)
    if path.stat().st_size < 1024 * 1024:
        errors.append("installer is unexpectedly small")
    with path.open("rb") as executable:
        if executable.read(2) != b"MZ":
            errors.append("installer is not a Windows PE executable")
    return tuple(errors)


def main(arguments: list[str] | None = None) -> int:
    values = sys.argv[1:] if arguments is None else arguments
    if len(values) != 2:
        print("Usage: check_installer.py <installer.exe> <version>")
        return 2
    errors = installer_errors(Path(values[0]), values[1])
    if errors:
        for error in errors:
            print(f"- {error}")
        return 1
    print(f"Installer verified: {values[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
