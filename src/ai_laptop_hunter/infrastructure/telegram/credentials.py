"""Store Telegram credentials as one atomic secret in the operating-system vault."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib import import_module
from typing import Protocol, cast

from pydantic import SecretStr

from ai_laptop_hunter.domain.errors import ConfigurationError

_SERVICE_NAME = "AI Laptop Hunter"
_ACCOUNT_NAME = "telegram-bot"
_TOKEN_PATTERN = re.compile(r"^[0-9]{5,20}:[A-Za-z0-9_-]{30,128}$")
_CHAT_ID_PATTERN = re.compile(r"^-?[0-9]{1,20}$")


class CredentialVault(Protocol):
    def get_password(self, service_name: str, username: str) -> str | None: ...

    def set_password(self, service_name: str, username: str, password: str) -> None: ...


@dataclass(frozen=True, slots=True)
class TelegramCredentials:
    token: SecretStr
    chat_id: str

    def __post_init__(self) -> None:
        validated_telegram_token(self.token.get_secret_value())
        if not _CHAT_ID_PATTERN.fullmatch(self.chat_id):
            raise ValueError("Некорректный Chat ID Telegram")


def validated_telegram_token(value: str) -> SecretStr:
    if not _TOKEN_PATTERN.fullmatch(value):
        raise ValueError("Некорректный формат token Telegram-бота")
    return SecretStr(value)


class TelegramCredentialStore:
    """Keep token and chat ID out of TOML, SQLite, logs, and backups."""

    def __init__(self, vault: CredentialVault | None = None) -> None:
        self._vault = vault

    def load(self) -> TelegramCredentials | None:
        raw = self._backend().get_password(_SERVICE_NAME, _ACCOUNT_NAME)
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict) or set(payload) != {"version", "token", "chat_id"}:
                raise ValueError("unexpected credential fields")
            if payload["version"] != 1:
                raise ValueError("unsupported credential version")
            token = payload["token"]
            chat_id = payload["chat_id"]
            if not isinstance(token, str) or not isinstance(chat_id, str):
                raise ValueError("credential values must be strings")
            return TelegramCredentials(SecretStr(token), chat_id)
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ConfigurationError(
                "Данные Telegram в хранилище Windows повреждены"
            ) from error

    def save(self, credentials: TelegramCredentials) -> None:
        payload = json.dumps(
            {
                "version": 1,
                "token": credentials.token.get_secret_value(),
                "chat_id": credentials.chat_id,
            },
            ensure_ascii=True,
            separators=(",", ":"),
        )
        try:
            self._backend().set_password(_SERVICE_NAME, _ACCOUNT_NAME, payload)
        except Exception as error:
            raise ConfigurationError(
                "Не удалось сохранить данные Telegram в хранилище Windows"
            ) from error

    def _backend(self) -> CredentialVault:
        if self._vault is not None:
            return self._vault
        try:
            backend = import_module("keyring")
        except ImportError as error:
            raise ConfigurationError(
                "Компоненты поддержки Telegram не установлены"
            ) from error
        selected = backend.get_keyring()
        selected_type = type(selected)
        if selected_type.__module__ != "keyring.backends.Windows":
            raise ConfigurationError(
                "Для Telegram требуется Диспетчер учётных данных Windows"
            )
        return cast(CredentialVault, backend)
