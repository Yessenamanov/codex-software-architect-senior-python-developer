import { extractCurrentPage, ExtractionError, type PagePort } from "./olx_extractor.js";

interface ExtractPageCommand {
  command: "extract_current_page";
  sourceSearchId?: string;
}

interface ReadyCommand {
  command: "collector_ready";
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (isReadyCommand(message)) {
    // This handshake confirms the script is installed. The collector separately
    // waits for extractable listing DOM, including deferred background hydration.
    sendResponse({ ready: true });
    return;
  }
  if (!isExtractPageCommand(message)) {
    return;
  }
  try {
    const page: PagePort = {
      title: document.title,
      bodyText: document.body?.innerText ?? "",
      textContent: document.textContent,
      getAttribute: document.documentElement.getAttribute.bind(document.documentElement),
      querySelector: document.querySelector.bind(document),
      querySelectorAll: document.querySelectorAll.bind(document),
    };
    const extraction = extractCurrentPage(
      page,
      window.location.href,
      new Date().toISOString(),
      message.sourceSearchId,
    );
    sendResponse({ ok: true, extraction });
  } catch (error) {
    if (error instanceof ExtractionError) {
      sendResponse({ ok: false, code: error.code, detail: error.message, dom_pending: error.domPending });
      return;
    }
    sendResponse({ ok: false, code: "selector_contract_changed", detail: "Unexpected parser error" });
  }
});

function isExtractPageCommand(value: unknown): value is ExtractPageCommand {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  if (Reflect.get(value, "command") !== "extract_current_page") {
    return false;
  }
  const sourceSearchId = Reflect.get(value, "sourceSearchId");
  return sourceSearchId === undefined || typeof sourceSearchId === "string";
}

function isReadyCommand(value: unknown): value is ReadyCommand {
  return (
    typeof value === "object" &&
    value !== null &&
    Reflect.get(value, "command") === "collector_ready"
  );
}
