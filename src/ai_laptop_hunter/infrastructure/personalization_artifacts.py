"""Local immutable model files and explicit Stage 7D selection metadata."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_laptop_hunter.application.personalization_artifact import (
    PersonalizationArtifact,
    PersonalizationArtifactError,
)

_ID = re.compile(r"[0-9a-f]{64}\Z")
_LIFECYCLE_SCHEMA_VERSION = "1"


class PersonalizationStoreError(ValueError):
    """Missing, corrupt, or conflicting local personalization state."""


@dataclass(frozen=True, slots=True)
class PersonalizationSelection:
    """Explicit eligibility for shadow inference; never ranking activation."""

    selected_artifact_id: str | None = None
    history: tuple[str | None, ...] = ()


class PersonalizationArtifactStore:
    def __init__(self, application_data: Path) -> None:
        root = application_data / "personalization"
        self._artifacts = root / "artifacts"
        self._selection = root / "selection.json"

    def _path(self, artifact_id: str) -> Path:
        if type(artifact_id) is not str or not _ID.fullmatch(artifact_id):
            raise PersonalizationStoreError("Invalid artifact ID")
        return self._artifacts / f"{artifact_id}.json"

    def save(self, artifact: PersonalizationArtifact) -> str:
        # Revalidate even caller-created objects before deriving a trusted filename.
        try:
            checked = PersonalizationArtifact.from_bytes(artifact.canonical_bytes)
        except PersonalizationArtifactError as error:
            raise PersonalizationStoreError("Invalid artifact for storage") from error
        if checked.artifact_id != artifact.artifact_id:
            raise PersonalizationStoreError("Artifact ID differs from content")
        target = self._path(checked.artifact_id)
        self._artifacts.mkdir(parents=True, exist_ok=True)
        temporary = _temporary(self._artifacts, checked.canonical_bytes)
        try:
            try:
                # Hard-link creation is atomic and refuses to overwrite an immutable artifact.
                os.link(temporary, target)
            except FileExistsError as error:
                if target.read_bytes() != checked.canonical_bytes:
                    raise PersonalizationStoreError(
                        "Artifact ID collision or modified file"
                    ) from error
        finally:
            temporary.unlink(missing_ok=True)
        return checked.artifact_id

    def load(self, artifact_id: str, *, check_prediction: bool = True) -> PersonalizationArtifact:
        target = self._path(artifact_id)
        try:
            raw = target.read_bytes()
            artifact = PersonalizationArtifact.from_bytes(raw, check_prediction=check_prediction)
        except (OSError, PersonalizationArtifactError) as error:
            raise PersonalizationStoreError("Artifact missing or corrupt") from error
        if artifact.artifact_id != artifact_id:
            raise PersonalizationStoreError("Artifact filename/content mismatch")
        return artifact

    def list_ids(self) -> tuple[str, ...]:
        if not self._artifacts.exists():
            return ()
        return tuple(sorted(path.stem for path in self._artifacts.iterdir()
                            if path.is_file() and _ID.fullmatch(path.stem)
                            and path.suffix == ".json"))

    def selection(self, *, check_prediction: bool = True) -> PersonalizationSelection:
        if not self._selection.exists():
            return PersonalizationSelection()
        try:
            raw = self._selection.read_bytes()
            if len(raw) > 1024 * 1024:
                raise PersonalizationStoreError("Selection state exceeds size limit")
            row = json.loads(raw, object_pairs_hook=_unique_pairs)
            if (not isinstance(row, dict) or set(row) != {"schema_version",
                    "selected_artifact_id", "history"}
                    or row["schema_version"] != _LIFECYCLE_SCHEMA_VERSION
                    or not isinstance(row["history"], list)
                    or len(row["history"]) > 10000):
                raise PersonalizationStoreError("Invalid selection state")
            selected = row["selected_artifact_id"]
            history = row["history"]
            for artifact_id in [selected, *history]:
                if artifact_id is not None:
                    self.load(artifact_id, check_prediction=check_prediction)
            if selected is None and not history:
                return PersonalizationSelection()
            if not history or history[0] is not None or any(
                prior == current
                for prior, current in zip(history, [*history[1:], selected], strict=True)
            ):
                raise PersonalizationStoreError("Invalid selection history")
            return PersonalizationSelection(selected, tuple(history))
        except (OSError, ValueError, TypeError, json.JSONDecodeError, RecursionError) as error:
            raise PersonalizationStoreError("Selection state is corrupt") from error

    def select(self, artifact_id: str) -> PersonalizationSelection:
        self.load(artifact_id)
        current = self.selection()
        if current.selected_artifact_id == artifact_id:
            return current
        next_state = PersonalizationSelection(artifact_id,
                                               (*current.history, current.selected_artifact_id))
        self._write_selection(next_state)
        return next_state

    def rollback(self) -> PersonalizationSelection:
        current = self.selection()
        if not current.history:
            raise PersonalizationStoreError("No previous selection to restore")
        previous = current.history[-1]
        if previous is not None:
            self.load(previous)
        next_state = PersonalizationSelection(previous, current.history[:-1])
        self._write_selection(next_state)
        return next_state

    def _write_selection(self, state: PersonalizationSelection) -> None:
        payload = {"schema_version": _LIFECYCLE_SCHEMA_VERSION,
                   "selected_artifact_id": state.selected_artifact_id,
                   "history": state.history}
        raw = (json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False) + "\n").encode("utf-8")
        self._selection.parent.mkdir(parents=True, exist_ok=True)
        temporary = _temporary(self._selection.parent, raw)
        try:
            os.replace(temporary, self._selection)
        finally:
            temporary.unlink(missing_ok=True)


def _temporary(directory: Path, content: bytes) -> Path:
    with tempfile.NamedTemporaryFile(mode="wb", prefix=".personalization-", suffix=".tmp",
                                     dir=directory, delete=False) as stream:
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            Path(stream.name).unlink(missing_ok=True)
            raise
        return Path(stream.name)


def _unique_pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise PersonalizationStoreError("Duplicate selection state key")
        result[key] = value
    return result
