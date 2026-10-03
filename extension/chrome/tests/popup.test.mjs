import assert from "node:assert/strict";
import test from "node:test";

const unavailable = "Расширение недоступно. Перезагрузите расширение в Chrome и повторите попытку.";

async function openPopup(sendMessage, lastError) {
  const elements = new Map(["status", "extension-id", "token", "save"].map((id) => [id, {
    textContent: "", value: "", disabled: false,
    addEventListener(_event, handler) { this.click = handler; },
  }]));
  globalThis.document = { getElementById: (id) => elements.get(id) };
  globalThis.chrome = { runtime: { sendMessage, lastError } };
  try {
    await import(`../dist/popup.js?test=${crypto.randomUUID()}`);
    return elements;
  } catch (error) {
    delete globalThis.document;
    delete globalThis.chrome;
    throw error;
  }
}

test("initial refresh catches a native messaging rejection without leaking English", async () => {
  const elements = await openPopup(async () => {
    throw new Error("Could not establish connection. Receiving end does not exist.");
  });
  try {
    assert.equal(elements.get("status").textContent, unavailable);
  } finally {
    delete globalThis.document;
    delete globalThis.chrome;
  }
});

test("undefined status translates Chrome lastError", async () => {
  const elements = await openPopup(async () => undefined, {
    message: "The message port closed before a response was received.",
  });
  try {
    assert.equal(elements.get("status").textContent, unavailable);
  } finally {
    delete globalThis.document;
    delete globalThis.chrome;
  }
});

test("pairing failure preserves user guidance and enables retry", async () => {
  const elements = await openPopup(async ({ command }) => command === "pair"
    ? { ok: false, error: "Код сопряжения слишком короткий" }
    : { detail: "Подключено к Cookie Fresh", extensionId: "extension-id" });
  try {
    elements.get("token").value = "short";
    await elements.get("save").click();
    assert.equal(elements.get("status").textContent, "Код сопряжения слишком короткий");
    assert.equal(elements.get("save").disabled, false);
  } finally {
    delete globalThis.document;
    delete globalThis.chrome;
  }
});
