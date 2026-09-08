import json

import pytest
from pydantic import SecretStr

from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.infrastructure.telegram.credentials import (
    TelegramCredentials,
    TelegramCredentialStore,
)


class FakeVault:
    def __init__(self) -> None:
        self.value: str | None = None

    def get_password(self, _service_name: str, _username: str) -> str | None:
        return self.value

    def set_password(self, _service_name: str, _username: str, password: str) -> None:
        self.value = password


def test_telegram_credentials_round_trip_as_one_redacted_vault_secret() -> None:
    vault = FakeVault()
    store = TelegramCredentialStore(vault)
    credentials = TelegramCredentials(SecretStr("123456:abcdefghijklmnopqrstuvwxyzABCDE"), "42")

    store.save(credentials)
    loaded = store.load()

    assert loaded is not None
    assert loaded.chat_id == "42"
    assert loaded.token.get_secret_value() == credentials.token.get_secret_value()
    assert credentials.token.get_secret_value() not in repr(credentials)
    assert vault.value is not None
    assert set(json.loads(vault.value)) == {"version", "token", "chat_id"}


def test_telegram_credentials_reject_invalid_or_partial_vault_payload() -> None:
    vault = FakeVault()
    vault.value = '{"version":1,"token":"secret"}'

    with pytest.raises(ConfigurationError, match="хранилище Windows повреждены"):
        TelegramCredentialStore(vault).load()


@pytest.mark.parametrize(
    ("token", "chat_id"),
    [
        ("not-a-token", "42"),
        ("123456:abcdefghijklmnopqrstuvwxyzABCDE", "chat-id"),
    ],
)
def test_telegram_credentials_validate_external_identifiers(token: str, chat_id: str) -> None:
    with pytest.raises(ValueError, match="Некоррект"):
        TelegramCredentials(SecretStr(token), chat_id)
