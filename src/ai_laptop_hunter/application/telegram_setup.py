"""User-initiated Telegram setup workflow."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import SecretStr

from ai_laptop_hunter.infrastructure.telegram.credentials import (
    TelegramCredentials,
    validated_telegram_token,
)


@dataclass(frozen=True, slots=True)
class TelegramSetupResult:
    connected: bool


class TelegramSetupClient(Protocol):
    def discover_private_chat(self, token: SecretStr) -> str: ...

    def send_text(self, credentials: TelegramCredentials, text: str) -> None: ...


class TelegramCredentialWriter(Protocol):
    def load(self) -> TelegramCredentials | None: ...

    def save(self, credentials: TelegramCredentials) -> None: ...


class TelegramSetupService:
    """Discover the user's private chat, verify delivery, then persist the credentials."""

    def __init__(
        self,
        client: TelegramSetupClient,
        credential_store: TelegramCredentialWriter,
        connected: Callable[[], None] | None = None,
    ) -> None:
        self._client = client
        self._credential_store = credential_store
        self._connected = connected

    def is_configured(self) -> bool:
        return self._credential_store.load() is not None

    def connect(self, raw_token: str) -> TelegramSetupResult:
        token = validated_telegram_token(raw_token.strip())
        chat_id = self._client.discover_private_chat(token)
        credentials = TelegramCredentials(token, chat_id)
        self._client.send_text(
            credentials,
            "✅ AI Laptop Hunter подключён. Telegram-уведомления будут приходить сюда.",
        )
        self._credential_store.save(credentials)
        if self._connected is not None:
            self._connected()
        return TelegramSetupResult(connected=True)
