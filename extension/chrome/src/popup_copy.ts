import type { RunControllerStatus } from "./run_controller.js";

/** Present collector progress without exposing internal identifiers or errors. */
export function runStatusText(status: RunControllerStatus): string {
  switch (status.phase) {
    case "idle": return "Ожидание запуска";
    case "summary": return /^Просмотрено страниц выдачи: \d+$/u.test(status.detail)
      ? status.detail : "Сбор карточек объявлений";
    case "detail": return /^Обработано новых\/изменённых: \d+ из \d+$/u.test(status.detail)
      ? status.detail : "Проверка объявлений";
    case "cancelled": return "Сбор отменён";
    case "completed": return status.detail
      .replace(/\btarget_reached\b/g, "цель достигнута")
      .replace(/\bresults_exhausted\b/g, "доступная выдача исчерпана")
      .replace(/\brequest_budget_exhausted\b/g, "достигнут защитный лимит запросов")
      .replace(/\btime_budget_reached\b/g, "время закончилось, продолжим в следующем запуске");
    case "failed": {
      if (PRIVATE_SCOPE_FAILURES.has(status.detail)) {
        return "OLX не подтвердил фильтр «Частные». Сбор остановлен. Повторите сбор позже.";
      }
      if (status.detail === "OLX вернул бизнес-продавца в выдаче «Частные»") {
        return "OLX вернул бизнес-продавца в выдаче «Частные». Сбор остановлен, объявление исключено.";
      }
      const detail = status.detail.toLowerCase();
      if (/captcha|challenge/.test(detail)) {
        return "OLX просит пройти проверку. Откройте OLX в Chrome и повторите сбор.";
      }
      if (/sign-in|login/.test(detail)) {
        return "Войдите в OLX через Chrome и повторите сбор.";
      }
      if (/denied access|access denied/.test(detail)) {
        return "OLX ограничил доступ. Повторите сбор позже.";
      }
      if (/selector|omitted required|extractor|page data|dom/.test(detail)) {
        return "Не удалось прочитать страницу OLX. Обновите расширение и повторите сбор.";
      }
      if (/timed out|timeout|deadline/.test(detail)) {
        return "Страница не ответила вовремя. Проверьте соединение и повторите сбор.";
      }
      return "Сбор остановлен. Проверьте соединение с Cookie Fresh и повторите сбор.";
    }
  }
}

const PRIVATE_SCOPE_FAILURES = new Set([
  "OLX «Частные» не подтверждены — сбор остановлен",
  "OLX «Частные» или параметры поиска не подтверждены",
  "Следующая страница OLX изменила параметры поиска",
]);

const PAIRING_MESSAGES = new Set([
  "Код сопряжения слишком короткий",
  "Не удалось сохранить код",
  "Ошибка сопряжения",
  "Версия расширения устарела. Обновите расширение из Cookie Fresh.",
]);

/** Only known pairing copy may pass through; native errors stay out of the popup. */
export function popupError(error: unknown): string {
  const message = error instanceof Error ? error.message : error;
  return typeof message === "string" && PAIRING_MESSAGES.has(message)
    ? message
    : "Расширение недоступно. Перезагрузите расширение в Chrome и повторите попытку.";
}
