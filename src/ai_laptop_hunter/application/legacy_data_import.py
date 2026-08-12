"""One-time, non-destructive import of the pre-installation SQLite database."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.infrastructure.backups import verify_backup


class LegacyImportStatus(StrEnum):
    IMPORTED = "imported"
    TARGET_EXISTS = "target_exists"
    SOURCE_NOT_FOUND = "source_not_found"


@dataclass(frozen=True, slots=True)
class LegacyImportResult:
    status: LegacyImportStatus
    source: Path | None = None


def import_legacy_database(
    candidates: tuple[Path, ...],
    target: Path,
) -> LegacyImportResult:
    """Publish a verified SQLite copy only when the new target does not exist."""
    if target.exists():
        return LegacyImportResult(LegacyImportStatus.TARGET_EXISTS)
    source = next((candidate for candidate in candidates if candidate.is_file()), None)
    if source is None:
        return LegacyImportResult(LegacyImportStatus.SOURCE_NOT_FOUND)
    if source.resolve() == target.resolve():
        return LegacyImportResult(LegacyImportStatus.TARGET_EXISTS)

    verify_backup(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{target.name}.{uuid4().hex}.importing"
    source_connection: sqlite3.Connection | None = None
    destination_connection: sqlite3.Connection | None = None
    try:
        source_connection = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
        destination_connection = sqlite3.connect(temporary)
        source_connection.backup(destination_connection)
        destination_connection.close()
        destination_connection = None
        verify_backup(temporary)
        if target.exists():
            raise PersistenceError("New database appeared during legacy import")
        os.replace(temporary, target)
    except (OSError, sqlite3.Error, PersistenceError) as error:
        if isinstance(error, PersistenceError):
            raise
        raise PersistenceError("Unable to import legacy database") from error
    finally:
        if destination_connection is not None:
            destination_connection.close()
        if source_connection is not None:
            source_connection.close()
        if temporary.exists():
            temporary.unlink()
    return LegacyImportResult(LegacyImportStatus.IMPORTED, source)
