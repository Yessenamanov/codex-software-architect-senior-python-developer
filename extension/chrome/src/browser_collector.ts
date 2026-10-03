import type { PageExtraction } from "./olx_extractor.js";
import type { SearchDefinition } from "./protocol.js";

export type BrowserCollectionErrorCode =
  | "navigation_timeout"
  | "navigation_error"
  | "tab_closed"
  | "content_script_unavailable"
  | "extension_unavailable"
  | "access_denied"
  | "captcha_required"
  | "login_required"
  | "listing_removed"
  | "selector_contract_changed"
  | "listing_identity_mismatch"
  | "malformed_response"
  | "private_scope_unverified"
  | "seller_scope_mismatch";

export class BrowserCollectionError extends Error {
  constructor(
    readonly code: BrowserCollectionErrorCode,
    message: string,
  ) {
    super(message);
    this.name = "BrowserCollectionError";
  }
}

export interface BrowserCollector {
  collectSearch(search: SearchDefinition, timeoutMs: number): Promise<PageExtraction>;
  collectDetail(url: string, timeoutMs: number): Promise<PageExtraction>;
  cancel(): Promise<void>;
}

interface ExtractionResponse {
  ok: boolean;
  extraction?: PageExtraction;
  code?: BrowserCollectionErrorCode;
  detail?: string;
  dom_pending?: boolean;
}

interface ReadyResponse {
  ready: boolean;
}

export class ChromeTabCollector implements BrowserCollector {
  private activeTabId: number | undefined;

  async collectSearch(search: SearchDefinition, timeoutMs: number): Promise<PageExtraction> {
    return this.collect(search.url, timeoutMs, search.search_id);
  }

  async collectDetail(url: string, timeoutMs: number): Promise<PageExtraction> {
    return this.collect(url, timeoutMs);
  }

  async cancel(): Promise<void> {
    const tabId = this.activeTabId;
    this.activeTabId = undefined;
    if (tabId !== undefined) {
      await chrome.tabs.remove(tabId).catch(() => undefined);
    }
  }

  private async collect(
    url: string,
    timeoutMs: number,
    sourceSearchId?: string,
  ): Promise<PageExtraction> {
    if (this.activeTabId !== undefined) {
      throw new BrowserCollectionError(
        "navigation_error",
        "Collector attempted to overlap controlled tabs",
      );
    }
    let tabId: number | undefined;
    const deadline = Date.now() + timeoutMs;
    try {
      let tab: chrome.tabs.Tab;
      try {
        tab = await chrome.tabs.create({ url, active: false });
      } catch (error) {
        throw new BrowserCollectionError(
          "extension_unavailable",
          errorMessage(error, "Chrome could not create a controlled tab"),
        );
      }
      if (tab.id === undefined) {
        throw new BrowserCollectionError("extension_unavailable", "Chrome did not create a tab");
      }
      tabId = tab.id;
      this.activeTabId = tabId;
      await waitForComplete(tabId, tab.status, remainingMilliseconds(deadline));
      await waitForContentScript(tabId, remainingMilliseconds(deadline));
      return await waitForListingDom(tabId, deadline, sourceSearchId);
    } catch (error) {
      if (error instanceof BrowserCollectionError) {
        throw error;
      }
      throw classifyChromeError(error, "Chrome navigation failed");
    } finally {
      if (tabId !== undefined) {
        await chrome.tabs.remove(tabId).catch(() => undefined);
      }
      if (this.activeTabId === tabId) {
        this.activeTabId = undefined;
      }
    }
  }
}

async function waitForListingDom(
  tabId: number,
  deadline: number,
  sourceSearchId?: string,
): Promise<PageExtraction> {
  let empty: PageExtraction | undefined;
  let emptySamples = 0;
  let emptySince: number | undefined;
  const minimumEmptyStabilityMs = Math.min(1_000, Math.max(0, deadline - Date.now()) / 2);
  let lastError: BrowserCollectionError | undefined;
  // document_idle / tab complete only prove document loading, not OLX hydration.
  // Poll from the service worker; hidden-page animation frames are not required.
  while (Date.now() < deadline) {
    let rawResponse: unknown;
    try {
      rawResponse = await withTimeout(chrome.tabs.sendMessage(tabId, {
        command: "extract_current_page",
        ...(sourceSearchId === undefined ? {} : { sourceSearchId }),
      }), remainingMilliseconds(deadline));
    } catch (error) {
      throw classifyChromeError(error, "OLX content-script request failed");
    }
    const response = asExtractionResponse(rawResponse);
    if (!response.ok) {
      lastError = new BrowserCollectionError(
        response.code ?? "selector_contract_changed", response.detail ?? "OLX extraction failed",
      );
      const pendingPrivateControls = lastError.code === "private_scope_unverified"
        && response.dom_pending === true;
      if (lastError.code !== "selector_contract_changed" && !pendingPrivateControls) throw lastError;
      empty = undefined;
      emptySamples = 0;
      emptySince = undefined;
    } else {
      if (response.extraction === undefined) {
        throw new BrowserCollectionError("malformed_response", "OLX extractor returned no page data");
      }
      const extraction = response.extraction;
      if (extraction.kind !== "search" || extraction.listings.length > 0) return extraction;
      empty = extraction;
      emptySamples += 1;
      emptySince ??= Date.now();
      lastError = undefined;
    }
    await sleep(Math.min(100, Math.max(0, deadline - Date.now())));
  }
  // A shell may temporarily advertise zero. Give it the whole existing navigation
  // budget, and accept zero only if it remained the last confirmed DOM state.
  if (empty !== undefined && emptySamples > 1 && emptySince !== undefined
      && Date.now() - emptySince >= minimumEmptyStabilityMs) {
    try {
      const tab = await chrome.tabs.get(tabId);
      if (tab.status !== "complete") {
        throw new BrowserCollectionError("navigation_timeout", "OLX page is still navigating");
      }
    } catch (error) {
      throw classifyChromeError(error, "Controlled tab unavailable");
    }
    return empty;
  }
  throw lastError ?? new BrowserCollectionError("navigation_timeout", "OLX listing DOM did not become ready");
}

function remainingMilliseconds(deadline: number): number {
  const remaining = deadline - Date.now();
  if (remaining <= 0) {
    throw new BrowserCollectionError("navigation_timeout", "OLX navigation timed out");
  }
  return remaining;
}

function withTimeout<T>(operation: Promise<T>, timeoutMs: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new BrowserCollectionError("navigation_timeout", "OLX extractor timed out"));
    }, timeoutMs);
    operation.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error: unknown) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

function waitForComplete(
  tabId: number,
  initialStatus: chrome.tabs.Tab["status"],
  timeoutMs: number,
): Promise<void> {
  if (initialStatus === "complete") {
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      cleanup();
      reject(new BrowserCollectionError("navigation_timeout", "OLX navigation timed out"));
    }, timeoutMs);
    const onUpdated = (updatedTabId: number, changeInfo: chrome.tabs.TabChangeInfo): void => {
      if (updatedTabId === tabId && changeInfo.status === "complete") {
        cleanup();
        resolve();
      }
    };
    const onRemoved = (removedTabId: number): void => {
      if (removedTabId === tabId) {
        cleanup();
        reject(new BrowserCollectionError("tab_closed", "Controlled tab was closed"));
      }
    };
    const cleanup = (): void => {
      clearTimeout(timer);
      chrome.tabs.onUpdated.removeListener(onUpdated);
      chrome.tabs.onRemoved.removeListener(onRemoved);
    };
    chrome.tabs.onUpdated.addListener(onUpdated);
    chrome.tabs.onRemoved.addListener(onRemoved);
    // Navigation may finish between tabs.create resolving and listener registration.
    void chrome.tabs.get(tabId).then(
      (tab) => { if (tab.status === "complete") onUpdated(tabId, { status: "complete" }); },
      (error: unknown) => { cleanup(); reject(classifyChromeError(error, "Controlled tab unavailable")); },
    );
  });
}

async function waitForContentScript(tabId: number, timeoutMs: number): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let lastError: unknown;
  while (Date.now() < deadline) {
    try {
      const value = await withTimeout(
        chrome.tabs.sendMessage(tabId, { command: "collector_ready" }),
        Math.min(1_000, remainingMilliseconds(deadline)),
      );
      if (isReadyResponse(value)) {
        return;
      }
      throw new BrowserCollectionError(
        "malformed_response",
        "Content script returned an invalid readiness response",
      );
    } catch (error) {
      if (error instanceof BrowserCollectionError && error.code === "malformed_response") {
        throw error;
      }
      lastError = error;
      if (classifyChromeError(error, "Content script unavailable").code === "tab_closed") {
        throw classifyChromeError(error, "Controlled tab was closed");
      }
      await sleep(Math.min(100, remainingMilliseconds(deadline))).catch(() => undefined);
    }
  }
  throw new BrowserCollectionError(
    "content_script_unavailable",
    errorMessage(lastError, "OLX content script did not become ready"),
  );
}

function classifyChromeError(error: unknown, fallback: string): BrowserCollectionError {
  if (error instanceof BrowserCollectionError) {
    return error;
  }
  const detail = errorMessage(error, fallback);
  const lowered = detail.toLocaleLowerCase("en");
  if (lowered.includes("no tab with id") || lowered.includes("tab was closed")) {
    return new BrowserCollectionError("tab_closed", detail);
  }
  if (
    lowered.includes("receiving end does not exist") ||
    lowered.includes("could not establish connection")
  ) {
    return new BrowserCollectionError("content_script_unavailable", detail);
  }
  return new BrowserCollectionError("navigation_error", detail);
}

function asExtractionResponse(value: unknown): ExtractionResponse {
  if (typeof value !== "object" || value === null || typeof Reflect.get(value, "ok") !== "boolean") {
    throw new BrowserCollectionError(
      "malformed_response",
      "OLX extractor returned an invalid response",
    );
  }
  return value as ExtractionResponse;
}

function isReadyResponse(value: unknown): value is ReadyResponse {
  return typeof value === "object" && value !== null && Reflect.get(value, "ready") === true;
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error && error.message.trim() ? error.message : fallback;
}

function sleep(milliseconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}
