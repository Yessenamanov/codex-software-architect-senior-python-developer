"""Small, token-safe Telegram Bot API adapter."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import SecretStr

from ai_laptop_hunter.domain.errors import ExternalServiceError
from ai_laptop_hunter.domain.notifications import PendingNotification
from ai_laptop_hunter.infrastructure.telegram.credentials import TelegramCredentials

_API_ROOT = "https://api.telegram.org"
_MAX_MESSAGE_CHARACTERS = 4096


class TelegramDeliveryError(ExternalServiceError):
    """A sanitized Bot API failure that never contains credentials or remote payloads."""

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class TelegramApiResponse:
    status_code: int
    payload: Mapping[str, Any] | None


TelegramRequest = Callable[[str, Mapping[str, object], float], TelegramApiResponse]


class TelegramBotClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = 15,
        request: TelegramRequest | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("Telegram timeout must be positive")
        self._timeout_seconds = timeout_seconds
        self._request = request or _httpx_request

    def send_notification(
        self,
        credentials: TelegramCredentials,
        notification: PendingNotification,
    ) -> None:
        self.send_text(credentials, _message(notification))

    def send_text(self, credentials: TelegramCredentials, text: str) -> None:
        normalized = text.strip()
        if not normalized:
            raise ValueError("Сообщение Telegram не может быть пустым")
        response = self._request(
            _method_url(credentials.token, "sendMessage"),
            {
                "chat_id": credentials.chat_id,
                "text": normalized[:_MAX_MESSAGE_CHARACTERS],
                "link_preview_options": {"is_disabled": True},
            },
            self._timeout_seconds,
        )
        _require_success(response)

    def discover_private_chat(self, token: SecretStr) -> str:
        response = self._request(
            _method_url(token, "getUpdates"),
            {
                "offset": -100,
                "limit": 100,
                "timeout": 0,
                "allowed_updates": ["message"],
            },
            self._timeout_seconds,
        )
        _require_success(response)
        result = None if response.payload is None else response.payload.get("result")
        if not isinstance(result, list):
            raise TelegramDeliveryError("Telegram returned invalid updates", retryable=True)
        for update in reversed(result):
            if not isinstance(update, dict):
                continue
            message = update.get("message")
            chat = message.get("chat") if isinstance(message, dict) else None
            chat_id = chat.get("id") if isinstance(chat, dict) else None
            if (
                isinstance(chat, dict)
                and chat.get("type") == "private"
                and isinstance(chat_id, int)
            ):
                return str(chat_id)
        raise TelegramDeliveryError(
            "Не найдено личное сообщение боту. Сначала отправьте ему любое сообщение",
            retryable=True,
        )


def _method_url(token: SecretStr, method: str) -> str:
    return f"{_API_ROOT}/bot{token.get_secret_value()}/{method}"


def _message(notification: PendingNotification) -> str:
    facts = ["Cookie Fresh — Выгодное", "", " ".join(notification.title.split())[:300]]
    if notification.notification_type == "deal_hot":
        quick_sale = _range(
            notification.quick_sale_low_minor,
            notification.quick_sale_base_minor,
            notification.quick_sale_high_minor,
        )
        margin = _range(
            notification.margin_low_minor,
            notification.margin_base_minor,
            notification.margin_high_minor,
        )
        facts.extend(
            (
                "",
                f"Цена: {_money(notification.current_price_minor)}",
                f"Быстрая продажа: {quick_sale}",
                f"Ориентир продажи: {_money(notification.quick_sale_base_minor)}",
                f"Маржа: {margin}",
                f"Ориентир прибыли: {_money(notification.margin_base_minor)}",
                f"Уверенность: {_confidence_label(notification.confidence)}",
                "",
                notification.source_url,
            )
        )
        return "\n".join(facts)[:_MAX_MESSAGE_CHARACTERS]
    if notification.current_price_minor is not None:
        currency = "₸" if notification.currency_code == "KZT" else notification.currency_code or ""
        price = f"{notification.current_price_minor:,}".replace(",", " ")
        facts.extend(("", f"Цена: {price} {currency}".rstrip()))
    if notification.rating is not None:
        facts.extend(("", f"Рейтинг: {notification.rating}/100"))
    facts.extend(("", notification.source_url))
    return "\n".join(facts)[:_MAX_MESSAGE_CHARACTERS]


def _money(value: int | None) -> str:
    return "—" if value is None else f"{value:,} ₸".replace(",", " ")


def _range(low: int | None, base: int | None, high: int | None) -> str:
    if low is not None and high is not None:
        if low == high:
            return _money(low)
        return f"{low:,}–{high:,} ₸".replace(",", " ")
    if low is not None:
        return f"от {_money(low)}"
    if high is not None:
        return f"до {_money(high)}"
    return _money(base)


def _require_success(response: TelegramApiResponse) -> None:
    payload = response.payload
    if response.status_code == 200 and payload is not None and payload.get("ok") is True:
        return
    remote_code = payload.get("error_code") if payload is not None else None
    code = remote_code if isinstance(remote_code, int) else response.status_code
    if code in {401, 403}:
        raise TelegramDeliveryError(
            "Telegram отклонил ключ бота или доступ к чату",
            retryable=False,
        )
    if code == 400:
        raise TelegramDeliveryError(
            "Telegram отклонил получателя или сообщение",
            retryable=False,
        )
    if code == 409:
        raise TelegramDeliveryError(
            "Обновления этого Telegram-бота уже подключены к другому приложению",
            retryable=False,
        )
    if code == 429 or code >= 500:
        raise TelegramDeliveryError("Telegram временно недоступен", retryable=True)
    raise TelegramDeliveryError("Telegram вернул некорректный ответ", retryable=True)


def _httpx_request(
    url: str,
    payload: Mapping[str, object],
    timeout_seconds: float,
) -> TelegramApiResponse:
    try:
        import httpx
    except ImportError as error:
        raise TelegramDeliveryError(
            "Поддержка Telegram не установлена",
            retryable=False,
        ) from error
    try:
        response = httpx.post(
            url,
            json=dict(payload),
            timeout=timeout_seconds,
            follow_redirects=False,
        )
        parsed = response.json()
    except httpx.HTTPError:
        raise TelegramDeliveryError(
            "Сетевой запрос к Telegram не выполнен",
            retryable=True,
        ) from None
    except ValueError as error:
        raise TelegramDeliveryError(
            "Telegram вернул некорректный ответ",
            retryable=True,
        ) from error
    return TelegramApiResponse(
        status_code=response.status_code,
        payload=parsed if isinstance(parsed, dict) else None,
    )


def _confidence_label(value: str | None) -> str:
    return {"high": "высокая", "medium": "средняя", "low": "низкая"}.get(
        value or "", "неизвестна"
    )
