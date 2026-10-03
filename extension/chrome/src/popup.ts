import { popupError } from "./popup_copy.js";

interface CollectorStatus {
  status: string;
  detail: string;
  extensionId: string;
}

export {};

const statusElement = requiredElement<HTMLParagraphElement>("status");
const extensionIdElement = requiredElement<HTMLElement>("extension-id");
const tokenElement = requiredElement<HTMLInputElement>("token");
const saveElement = requiredElement<HTMLButtonElement>("save");

saveElement.addEventListener("click", async () => {
  saveElement.disabled = true;
  try {
    const response = (await chrome.runtime.sendMessage({
      command: "pair",
      token: tokenElement.value.trim(),
    })) as { ok: boolean; error?: string };
    if (!response.ok) {
      throw new Error(response.error ?? "Не удалось сохранить код");
    }
    tokenElement.value = "";
    await refresh();
  } catch (error) {
    statusElement.textContent = popupError(error);
  } finally {
    saveElement.disabled = false;
  }
});

await refresh();

async function refresh(): Promise<void> {
  try {
    const response = (await chrome.runtime.sendMessage({ command: "collector_status" })) as
      | CollectorStatus
      | undefined;
    if (response === undefined) {
      statusElement.textContent = popupError(chrome.runtime.lastError?.message);
      return;
    }
    statusElement.textContent = response.detail;
    extensionIdElement.textContent = response.extensionId;
  } catch (error) {
    statusElement.textContent = popupError(error);
  }
}

function requiredElement<T extends HTMLElement>(id: string): T {
  const element = document.getElementById(id);
  if (element === null) {
    throw new Error(`Missing popup element: ${id}`);
  }
  return element as T;
}
