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
    statusElement.textContent = error instanceof Error ? error.message : "Ошибка сопряжения";
  } finally {
    saveElement.disabled = false;
  }
});

await refresh();

async function refresh(): Promise<void> {
  const response = (await chrome.runtime.sendMessage({ command: "collector_status" })) as
    | CollectorStatus
    | undefined;
  if (response === undefined) {
    statusElement.textContent = chrome.runtime.lastError?.message ?? "Фоновый процесс недоступен";
    return;
  }
  statusElement.textContent = response.detail;
  extensionIdElement.textContent = response.extensionId;
}

function requiredElement<T extends HTMLElement>(id: string): T {
  const element = document.getElementById(id);
  if (element === null) {
    throw new Error(`Missing popup element: ${id}`);
  }
  return element as T;
}
