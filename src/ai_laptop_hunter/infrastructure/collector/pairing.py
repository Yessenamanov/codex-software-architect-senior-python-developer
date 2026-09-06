"""Private local pairing-token persistence for the Chrome collector."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from pydantic import SecretStr

from ai_laptop_hunter.domain.errors import PersistenceError


class PairingTokenStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load_or_create(self) -> SecretStr:
        if self._path.exists():
            return self._load()
        token = secrets.token_urlsafe(48)
        self._write_atomic(token)
        return SecretStr(token)

    def _load(self) -> SecretStr:
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
            token = payload["token"]
        except (OSError, KeyError, json.JSONDecodeError, TypeError) as error:
            raise PersistenceError("Chrome collector pairing data is invalid") from error
        if not isinstance(token, str) or len(token) < 32:
            raise PersistenceError("Chrome collector pairing token is invalid")
        return SecretStr(token)

    def _write_atomic(self, token: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(f"{self._path.suffix}.tmp")
        try:
            temporary.write_text(json.dumps({"token": token}), encoding="utf-8")
            os.chmod(temporary, 0o600)
            os.replace(temporary, self._path)
        except OSError as error:
            if temporary.exists():
                temporary.unlink()
            raise PersistenceError("Cannot persist Chrome collector pairing data") from error
