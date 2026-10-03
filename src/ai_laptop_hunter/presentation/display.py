"""Russian presentation of persisted values without changing their domain meaning."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

DEAL_BAND_LABELS = {
    "hot": "Выгодное",
    "potential": "Перспективное",
    "ordinary": "Обычное",
    "bad": "Невыгодное",
}


def deal_band_label(value: str | None) -> str:
    return DEAL_BAND_LABELS.get(value or "", "Без оценки")


def _local_datetime(value: str | datetime | None) -> datetime | None:
    if value is None or value == "":
        return None
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        # Persisted timestamps are UTC, including older values without an offset.
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone()
    except (ValueError, OverflowError, OSError):
        return None


def format_datetime(value: str | datetime | None) -> str:
    local = _local_datetime(value)
    return "—" if local is None else local.strftime("%d.%m.%Y %H:%M")


def format_date(value: str | date | None) -> str:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.strftime("%d.%m.%Y")
    local = _local_datetime(value)
    return "—" if local is None else local.strftime("%d.%m.%Y")


def eligibility_label(value: str) -> str:
    return {
        "eligible": "Можно анализировать",
        "unknown_seller": "Продавец не определён",
        "filtered_blacklist": "Продавец заблокирован",
        "filtered_commercial": "Коммерческий продавец",
    }.get(value, "Статус не определён")


def eligibility_reason(value: str | None) -> str:
    return {
        "source supplied no stable seller identity":
            "Продавец не определён — объявление можно анализировать",
        "source supplied no stable seller identifier":
            "Продавец не определён — объявление можно анализировать",
        "manual whitelist": "Продавец в разрешённом списке",
        "manual blacklist": "Продавец заблокирован вручную",
        "seller classification unavailable": "Данных о продавце пока недостаточно",
        "automatic commercial policy": "Исключено по признакам коммерческого продавца",
        "seller remains eligible": "Объявление можно анализировать",
        "blacklist removed; re-evaluate on next observation":
            "Блокировка снята — статус обновится при следующей проверке",
        "whitelist removed; re-evaluate on next observation":
            "Разрешение снято — статус обновится при следующей проверке",
    }.get(value or "", "—" if not value else "Причина не определена")


def seller_reason(value: str) -> str:
    patterns = (
        (r"(\d+) active listings observed", "Активных объявлений: {}"),
        (r"(\d+) laptop listings observed", "Объявлений о ноутбуках: {}"),
        (r"(\d+) repeated title or description patterns", "Повторяющихся текстов: {}"),
        (r"(\d+) distinct laptop title patterns observed", "Разных моделей ноутбуков: {}"),
        (r"(\d+) listings observed in the last 30 days", "Объявлений за 30 дней: {}"),
    )
    for pattern, label in patterns:
        match = re.fullmatch(pattern, value)
        if match:
            return label.format(match.group(1))
    if value.startswith("commercial indicators: "):
        return "Признаки коммерческого продавца: " + value.partition(": ")[2]
    return eligibility_reason(value)


_USER_MESSAGES = {
    "Collector run city is missing": "Выберите город поиска в настройках и повторите запуск.",
    "Unable to read first-run state": "Не удалось проверить подготовку. Перезапустите приложение.",
    "Unable to save first-run state": "Не удалось сохранить подготовку. Повторите попытку.",
    "Cannot back up a missing database": "База не найдена. Перезапустите приложение.",
    "Backup filename collision": "Копия за эту секунду уже существует. Повторите через секунду.",
    "Unable to create SQLite backup": (
        "Не удалось создать копию. Проверьте свободное место на диске."
    ),
    "Backup file does not exist": "Файл копии не найден. Выберите другой файл.",
    "Backup failed SQLite integrity validation": "Копия повреждена. Выберите другую копию.",
    "Backup does not contain schema migration history": "Этот файл не является копией приложения.",
    "Backup uses a newer or unknown database schema":
        "Копия создана более новой версией. Обновите приложение перед восстановлением.",
    "Unable to validate SQLite backup": "Не удалось прочитать копию. Выберите другой файл.",
    "The active database cannot be used as a backup file":
        "Выберите резервную копию, а не текущую базу приложения.",
    "Unable to restore SQLite backup":
        "Восстановление не завершено. Проверьте доступ к диску и выберите другую копию.",
    "Displayed evaluation is stale; refresh before labelling":
        "Объявление изменилось. Обновите список и оцените его заново.",
    "A current evaluation with supported evidence is required":
        "Дождитесь новой оценки системы и обновите список.",
    "Only seller-eligible listings can be labelled":
        "Это объявление исключено из анализа. Проверьте статус продавца.",
    "Displayed evaluation is not eligible for review":
        "Эта оценка недоступна. Обновите список.",
    "Displayed evaluation does not belong to this listing":
        "Обновите список и снова выберите объявление.",
    "Unable to save rating feedback": "Не удалось сохранить оценку. Повторите попытку.",
    "Notes must not exceed 1000 characters": "Пояснение должно быть не длиннее 1000 символов.",
    "Deal has invalid required values": "Укажите модель и проверьте поля сделки.",
    "Deal monetary values must not be negative": "Суммы не могут быть отрицательными.",
    "Sale price must not be negative": "Цена продажи не может быть отрицательной.",
    "A sold deal requires an actual sale price": "Для проданной сделки укажите цену продажи.",
    "Deal cost must be positive": "Сумма расхода должна быть больше нуля.",
    "Deal was not found": "Сделка не найдена. Обновите список.",
    "Local settings could not be saved": "Не удалось сохранить настройки. Повторите попытку.",
    "Personalization settings could not be saved":
        "Не удалось сохранить настройки персонализации. Повторите попытку.",
    "Existing local settings are invalid": "Настройки повреждены. Перезапустите приложение.",
    "Automation settings could not be saved":
        "Не удалось сохранить настройки сбора. Повторите попытку.",
    "Search interval must be 5, 15, 30 or 60 minutes":
        "Выберите интервал 5, 15, 30 или 60 минут.",
    "Notification score must be within 0..100": "Порог уведомления должен быть от 0 до 100.",
    "Price-drop threshold must be within 0..100": "Снижение цены должно быть от 0 до 100%.",
    "Analysis paused or cancelled": "Анализ приостановлен или отменён",
    "OCR inference timed out": "Распознавание текста не завершилось вовремя",
}


def user_message(value: str) -> str:
    """Keep safe Russian validation text; never echo unknown developer errors or paths."""
    if value in _USER_MESSAGES:
        return _USER_MESSAGES[value]
    if re.search(r"[А-Яа-яЁё]", value) and not re.search(
        r"[A-Za-z]:[\\/]|HUMAN|artifact|shadow|legacy|runtime|AI[ _-]Laptop[ _-]Hunter"
        r"|\b[a-z]+_[a-z_]+\b", value,
        re.IGNORECASE,
    ):
        return diagnostic_message(value)
    return "Не удалось выполнить действие. Проверьте настройки и повторите попытку."


def diagnostic_message(value: str) -> str:
    """Make retained diagnostic details readable without changing stored evidence."""
    result = _USER_MESSAGES.get(value, value)
    for message, label in {
        "Проверка Chrome collector": "Проверка связи с Chrome",
        "Состояние коллектора недоступно в этой диагностике":
            "Состояние связи с Chrome недоступно",
        "Состояние worker недоступно в этой диагностике":
            "Состояние фонового анализа недоступно",
        "SQLite integrity_check: ok": "Целостность базы подтверждена",
    }.items():
        result = re.sub(re.escape(message), label, result, flags=re.IGNORECASE)
    result = re.sub(
        r"\b(\d+(?:[.,]\d+)?) GB\b",
        lambda match: match.group(1).replace(".", ",") + " ГБ", result,
    )
    result = re.sub(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?",
        lambda match: format_datetime(match.group()), result,
    )
    for code, label in {
        "starting": "запускается", "idle": "ожидание", "paused": "приостановлен",
        "retrying": "ожидается повторная попытка", "pending": "ожидает",
        "running": "выполняется", "succeeded": "завершено", "failed": "ошибка",
        "cancelled": "отменено", "interrupted": "прервано", "token": "ключ",
        "Chat ID": "идентификатор чата",
        "Collector": "Сбор", "worker": "фоновый процесс",
    }.items():
        result = re.sub(r"\b" + re.escape(code) + r"\b", label, result, flags=re.IGNORECASE)
    return result
