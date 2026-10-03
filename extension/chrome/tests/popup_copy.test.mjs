import assert from "node:assert/strict";
import test from "node:test";

import { popupError, runStatusText } from "../dist/popup_copy.js";

test("popup presents progress without search/listing IDs or raw English failures", () => {
  assert.equal(runStatusText({ runId: "run1", phase: "summary", detail: "Поиск internal_id" }),
    "Сбор карточек объявлений");
  assert.equal(runStatusText({ runId: "run1", phase: "detail", detail: "Проверка ID123" }),
    "Проверка объявлений");
  assert.equal(runStatusText({ runId: "run1", phase: "failed", detail: "OLX requires a browser challenge" }),
    "OLX просит пройти проверку. Откройте OLX в Chrome и повторите сбор.");
  assert.equal(runStatusText({ runId: "run1", phase: "failed", detail: "Unknown runtime error" }),
    "Сбор остановлен. Проверьте соединение с Cookie Fresh и повторите сбор.");
  const detail = "Прочитано карточек: 10 из 10. Новых/изменённых: 4. Сбор завершён";
  assert.equal(runStatusText({ runId: "run1", phase: "completed", detail }), detail);
});

test("completed popup copy translates every exhaustion code and preserves counters", () => {
  for (const [code, label] of Object.entries({
    target_reached: "цель достигнута",
    results_exhausted: "доступная выдача исчерпана",
    request_budget_exhausted: "достигнут защитный лимит запросов",
  })) {
    const prefix = "Прочитано карточек: 10 из 10. Новых/изменённых: 4. Сбор завершён: ";
    assert.equal(runStatusText({ runId: "run1", phase: "completed", detail: prefix + code }),
      prefix + label);
  }
});

test("popup errors preserve known pairing guidance and hide native/unknown details", () => {
  assert.equal(popupError(new Error("Код сопряжения слишком короткий")),
    "Код сопряжения слишком короткий");
  assert.equal(popupError("Версия расширения устарела. Обновите расширение из Cookie Fresh."),
    "Версия расширения устарела. Обновите расширение из Cookie Fresh.");
  const expected = "Расширение недоступно. Перезагрузите расширение в Chrome и повторите попытку.";
  for (const error of [
    new Error("Could not establish connection. Receiving end does not exist."),
    "The message port closed before a response was received.",
    "Неизвестная ошибка runtime C:\\Users\\Owner\\secret",
    undefined,
    { message: "native error" },
  ]) {
    assert.equal(popupError(error), expected);
  }
});
