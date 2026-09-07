import type { PageExtraction } from "./olx_extractor.js";
import type { SearchDefinition } from "./protocol.js";

export type BrowserCollectionErrorCode =
  | "navigation_timeout"
  | "access_denied"
  | "captcha_required"
  | "login_required"
  | "selector_contract_changed"
  | "listing_identity_mismatch";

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
        "selector_contract_changed",
        "Collector attempted to overlap controlled tabs",
      );
    }
    let tabId: number | undefined;
    const deadline = Date.now() + timeoutMs;
    try {
      const tab = await chrome.tabs.create({ url, active: true });
      if (tab.id === undefined) {
        throw new BrowserCollectionError("navigation_timeout", "Chrome did not create a tab");
      }
      tabId = tab.id;
      this.activeTabId = tabId;
      await waitForComplete(tabId, tab.status, remainingMilliseconds(deadline));
      const response = asExtractionResponse(
        await withTimeout(
          chrome.tabs.sendMessage(tabId, {
            command: "extract_current_page",
            ...(sourceSearchId === undefined ? {} : { sourceSearchId }),
          }),
          remainingMilliseconds(deadline),
        ),
      );
      if (!response.ok) {
        throw new BrowserCollectionError(
          response.code ?? "selector_contract_changed",
          response.detail ?? "OLX extraction failed",
        );
      }
      if (response.extraction === undefined) {
        throw new BrowserCollectionError(
          "selector_contract_changed",
          "OLX extractor returned no page data",
        );
      }
      return response.extraction;
    } catch (error) {
      if (error instanceof BrowserCollectionError) {
        throw error;
      }
      throw new BrowserCollectionError(
        "navigation_timeout",
        error instanceof Error ? error.message : "Chrome navigation failed",
      );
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
        reject(new BrowserCollectionError("navigation_timeout", "Controlled tab was closed"));
      }
    };
    const cleanup = (): void => {
      clearTimeout(timer);
      chrome.tabs.onUpdated.removeListener(onUpdated);
      chrome.tabs.onRemoved.removeListener(onRemoved);
    };
    chrome.tabs.onUpdated.addListener(onUpdated);
    chrome.tabs.onRemoved.addListener(onRemoved);
  });
}

function asExtractionResponse(value: unknown): ExtractionResponse {
  if (typeof value !== "object" || value === null || typeof Reflect.get(value, "ok") !== "boolean") {
    throw new BrowserCollectionError(
      "selector_contract_changed",
      "OLX extractor returned an invalid response",
    );
  }
  return value as ExtractionResponse;
}
