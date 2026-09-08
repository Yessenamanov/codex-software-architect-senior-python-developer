from collections.abc import Mapping

import pytest
from pydantic import SecretStr

from ai_laptop_hunter.domain.notifications import PendingNotification
from ai_laptop_hunter.infrastructure.telegram.client import (
    TelegramApiResponse,
    TelegramBotClient,
    TelegramDeliveryError,
)
from ai_laptop_hunter.infrastructure.telegram.credentials import TelegramCredentials

TOKEN = "123456:abcdefghijklmnopqrstuvwxyzABCDE"
CREDENTIALS = TelegramCredentials(SecretStr(TOKEN), "42")
NOTIFICATION = PendingNotification(
    idempotency_key="telegram:1",
    listing_id="listing",
    title="  Lenovo   ThinkPad  ",
    source_url="https://www.olx.kz/d/obyavlenie/example-IDlisting.html",
    current_price_minor=120_000,
    currency_code="KZT",
    rating=94,
)


def test_telegram_client_posts_bounded_plain_text_message() -> None:
    requests: list[tuple[str, dict[str, object], float]] = []

    def request(
        url: str, payload: Mapping[str, object], timeout: float
    ) -> TelegramApiResponse:
        requests.append((url, dict(payload), timeout))
        return TelegramApiResponse(200, {"ok": True, "result": {"message_id": 1}})

    TelegramBotClient(timeout_seconds=7, request=request).send_notification(
        CREDENTIALS, NOTIFICATION
    )

    url, payload, timeout = requests[0]
    assert url.endswith(f"/bot{TOKEN}/sendMessage")
    assert timeout == 7
    assert payload["chat_id"] == "42"
    assert "120 000 ₸" in str(payload["text"])
    assert "94/100" in str(payload["text"])
    assert NOTIFICATION.source_url in str(payload["text"])
    assert payload["link_preview_options"] == {"is_disabled": True}


def test_telegram_client_discovers_latest_private_chat_without_reading_message_text() -> None:
    requests: list[dict[str, object]] = []

    def request(
        _url: str, payload: Mapping[str, object], _timeout: float
    ) -> TelegramApiResponse:
        requests.append(dict(payload))
        return TelegramApiResponse(
            200,
            {
                "ok": True,
                "result": [
                    {"update_id": 1, "channel_post": {"chat": {"id": -100, "type": "channel"}}},
                    {"update_id": 2, "message": {"chat": {"id": 42, "type": "private"}}},
                ],
            },
        )

    chat_id = TelegramBotClient(request=request).discover_private_chat(CREDENTIALS.token)

    assert chat_id == "42"
    assert requests == [
        {"offset": -100, "limit": 100, "timeout": 0, "allowed_updates": ["message"]}
    ]


def test_telegram_client_reports_missing_private_message_as_retryable() -> None:
    client = TelegramBotClient(
        request=lambda _url, _payload, _timeout: TelegramApiResponse(
            200, {"ok": True, "result": []}
        )
    )

    with pytest.raises(TelegramDeliveryError, match="Не найдено личное сообщение") as captured:
        client.discover_private_chat(CREDENTIALS.token)

    assert captured.value.retryable is True


@pytest.mark.parametrize(
    ("status", "payload", "retryable"),
    [
        (401, {"ok": False, "error_code": 401}, False),
        (403, {"ok": False, "error_code": 403}, False),
        (400, {"ok": False, "error_code": 400}, False),
        (409, {"ok": False, "error_code": 409}, False),
        (429, {"ok": False, "error_code": 429}, True),
        (503, None, True),
        (200, {"ok": False}, True),
    ],
)
def test_telegram_client_classifies_failures_without_leaking_token(
    status: int, payload: dict[str, object] | None, retryable: bool
) -> None:
    client = TelegramBotClient(
        request=lambda _url, _payload, _timeout: TelegramApiResponse(status, payload)
    )

    with pytest.raises(TelegramDeliveryError) as captured:
        client.send_notification(CREDENTIALS, NOTIFICATION)

    assert captured.value.retryable is retryable
    assert TOKEN not in str(captured.value)
