from pydantic import SecretStr

from ai_laptop_hunter.application.telegram_setup import TelegramSetupService
from ai_laptop_hunter.infrastructure.telegram.credentials import TelegramCredentials


class FakeClient:
    def __init__(self) -> None:
        self.discovered_token: SecretStr | None = None
        self.sent: tuple[TelegramCredentials, str] | None = None

    def discover_private_chat(self, token: SecretStr) -> str:
        self.discovered_token = token
        return "42"

    def send_text(self, credentials: TelegramCredentials, text: str) -> None:
        self.sent = credentials, text


class FakeStore:
    def __init__(self) -> None:
        self.saved: TelegramCredentials | None = None

    def load(self) -> TelegramCredentials | None:
        return self.saved

    def save(self, credentials: TelegramCredentials) -> None:
        self.saved = credentials


def test_setup_discovers_chat_sends_test_then_saves_credentials() -> None:
    client = FakeClient()
    store = FakeStore()
    connected = 0

    def record_connected() -> None:
        nonlocal connected
        connected += 1

    service = TelegramSetupService(client, store, record_connected)

    result = service.connect(" 123456:abcdefghijklmnopqrstuvwxyzABCDE ")

    assert result.connected is True
    assert client.discovered_token is not None
    assert client.sent is not None
    assert "подключён" in client.sent[1]
    assert store.saved is client.sent[0]
    assert store.saved.chat_id == "42"
    assert connected == 1


def test_setup_reports_configuration_without_exposing_credentials() -> None:
    client = FakeClient()
    store = FakeStore()
    service = TelegramSetupService(client, store)

    assert service.is_configured() is False
    service.connect("123456:abcdefghijklmnopqrstuvwxyzABCDE")
    assert service.is_configured() is True


def test_direct_test_uses_stored_credentials_without_discovery_or_saving() -> None:
    client = FakeClient()
    store = FakeStore()
    store.saved = TelegramCredentials(SecretStr("123456:abcdefghijklmnopqrstuvwxyzABCDE"), "42")
    states: list[str] = []
    service = TelegramSetupService(client, store, test_result=states.append)
    original = store.saved
    result = service.test()
    assert result.connected
    assert client.discovered_token is None
    assert client.sent is not None and client.sent[0] is original
    assert store.saved is original
    assert states == ["ready"]


def test_failed_reconnect_keeps_previous_credentials_and_does_not_wake_runtime() -> None:
    import pytest

    from ai_laptop_hunter.infrastructure.telegram.client import TelegramDeliveryError

    class RejectingClient(FakeClient):
        def send_text(self, credentials: TelegramCredentials, text: str) -> None:
            raise TelegramDeliveryError("Telegram отклонил получателя", retryable=False)

    store = FakeStore()
    previous = TelegramCredentials(SecretStr("123456:abcdefghijklmnopqrstuvwxyzABCDE"), "17")
    store.saved = previous
    wakes: list[bool] = []
    service = TelegramSetupService(RejectingClient(), store, lambda: wakes.append(True))
    with pytest.raises(TelegramDeliveryError):
        service.connect("654321:abcdefghijklmnopqrstuvwxyzABCDE")
    assert store.saved is previous
    assert wakes == []
