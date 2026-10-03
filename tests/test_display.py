from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from ai_laptop_hunter.presentation.display import (
    deal_band_label,
    diagnostic_message,
    eligibility_label,
    eligibility_reason,
    format_date,
    format_datetime,
    seller_reason,
    user_message,
)


@pytest.mark.parametrize("value,label", [
    ("hot", "Выгодное"), ("potential", "Перспективное"),
    ("ordinary", "Обычное"), ("bad", "Невыгодное"), (None, "Без оценки"),
])
def test_band_presentation_keeps_internal_values(value: str | None, label: str) -> None:
    assert deal_band_label(value) == label


def test_dates_are_converted_to_machine_local_timezone() -> None:
    instant = datetime(2026, 10, 2, 23, 58, tzinfo=UTC)
    expected = instant.astimezone()
    assert format_datetime(instant.isoformat()) == expected.strftime("%d.%m.%Y %H:%M")
    assert format_datetime(instant.astimezone(timezone(timedelta(hours=5)))) == (
        expected.strftime("%d.%m.%Y %H:%M")
    )
    assert format_date(instant) == expected.strftime("%d.%m.%Y")
    assert format_date(date(2026, 10, 3)) == "03.10.2026"
    assert format_datetime("2026-10-02T23:58:00") == format_datetime(instant)
    assert format_datetime("2026-10-02T23:58:00Z") == format_datetime(instant)


@pytest.mark.parametrize("value", [None, "", "invalid", "2026-99-00T00:00:00"])
def test_invalid_dates_do_not_echo_raw_storage_values(value: str | None) -> None:
    assert format_datetime(value) == "—"
    assert format_date(value) == "—"


def test_reason_codes_do_not_leak_into_listings_and_sellers() -> None:
    assert eligibility_label("unknown_seller") == "Продавец не определён"
    assert eligibility_reason("source supplied no stable seller identity") == (
        "Продавец не определён — объявление можно анализировать"
    )
    assert eligibility_reason("unexpected_code") == "Причина не определена"
    assert eligibility_reason("blacklist removed; re-evaluate on next observation") == (
        "Блокировка снята — статус обновится при следующей проверке"
    )
    assert seller_reason("15 laptop listings observed") == "Объявлений о ноутбуках: 15"
    assert seller_reason("manual whitelist") == "Продавец в разрешённом списке"


def test_errors_are_actionable_and_unknown_paths_are_not_echoed() -> None:
    assert user_message("Displayed evaluation is stale; refresh before labelling") == (
        "Объявление изменилось. Обновите список и оцените его заново."
    )
    assert "AI Laptop Hunter" not in user_message(r"Ошибка C:\AI Laptop Hunter\config")
    assert "ai-laptop-hunter" not in user_message("Ошибка настройки ai-laptop-hunter")
    assert "ai_laptop_hunter" not in user_message("Не удалось открыть ai_laptop_hunter.sqlite3")
    assert "unknown_seller" not in user_message("Ошибка: unknown_seller")
    assert "unexpected_code" not in user_message("unexpected_code")
    timestamp = "2026-10-02T09:58:49+00:00"
    assert diagnostic_message(f"Состояние: retrying; {timestamp}") == (
        f"Состояние: ожидается повторная попытка; {format_datetime(timestamp)}"
    )


@pytest.mark.parametrize("state,label", [
    ("starting", "запускается"), ("idle", "ожидание"), ("paused", "приостановлен"),
    ("retrying", "ожидается повторная попытка"), ("failed", "ошибка"),
    ("running", "выполняется"), ("succeeded", "завершено"), ("cancelled", "отменено"),
])
def test_diagnostic_analysis_states_are_russian(state: str, label: str) -> None:
    assert diagnostic_message(f"Состояние: {state}; обработано: 3") == (
        f"Состояние: {label}; обработано: 3"
    )


@pytest.mark.parametrize("raw,expected", [
    ("Проверка Chrome collector", "Проверка связи с Chrome"),
    ("Состояние коллектора недоступно в этой диагностике",
     "Состояние связи с Chrome недоступно"),
    ("Collector завершился с ошибкой", "Сбор завершился с ошибкой"),
    ("Состояние worker недоступно в этой диагностике",
     "Состояние фонового анализа недоступно"),
    ("SQLite integrity_check: ok", "Целостность базы подтверждена"),
    ("50.3 GB доступно на диске базы", "50,3 ГБ доступно на диске базы"),
])
def test_diagnostic_copy_uses_natural_russian(raw: str, expected: str) -> None:
    assert diagnostic_message(raw) == expected
