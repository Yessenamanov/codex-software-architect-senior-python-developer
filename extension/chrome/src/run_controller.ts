import {
  BrowserCollectionError,
  type BrowserCollector,
} from "./browser_collector.js";
import type {
  ClientRunMessage,
  CollectorErrorCode,
  ExhaustionReason,
  ListingAcceptedMessage,
  ListingDetailMessage,
  ListingDispositionMessage,
  ListingSummaryMessage,
  RunRequestedMessage,
  SearchDefinition,
} from "./protocol.js";
import { envelope } from "./protocol.js";
import type {
  ListingDetailRecord,
  ListingSummaryRecord,
  SearchPageExtraction,
} from "./olx_extractor.js";

const MAX_NAVIGATION_ATTEMPTS = 3;
const MAX_NAVIGATION_BUDGET = 512;
const MAX_SEARCH_PAGES_PER_DEFINITION = 50;
const RETRYABLE_NAVIGATION_CODES = new Set<CollectorErrorCode>([
  "navigation_timeout",
  "navigation_error",
  "tab_closed",
  "content_script_unavailable",
]);

type CollectionAttempt<T> =
  | { collected: true; value: T }
  | { collected: false };

interface SearchCursor {
  definition: SearchDefinition;
  page: number;
  exhausted: boolean;
  pageUrls: Set<string>;
  resultSets: Set<string>;
}

export interface CollectorRunTransport {
  send(message: ClientRunMessage): Promise<void>;
  submitSummary(message: ListingSummaryMessage, timeoutMs: number): Promise<ListingDispositionMessage>;
  submitDetail(message: ListingDetailMessage, timeoutMs: number): Promise<ListingAcceptedMessage>;
}

export interface RunControllerStatus {
  runId: string | null;
  phase: "idle" | "search" | "detail" | "completed" | "failed" | "cancelled";
  detail: string;
}

export class CollectorRunController {
  private activeRunId: string | null = null;
  private cancelled = false;
  private cancellationSignal = createCancellationSignal();
  private navigationAttempts = 0;
  private currentStatus: RunControllerStatus = {
    runId: null,
    phase: "idle",
    detail: "Ожидание запуска",
  };

  constructor(
    private readonly browser: BrowserCollector,
    private readonly transport: CollectorRunTransport,
    private readonly now: () => number = Date.now,
    private readonly delay: (milliseconds: number) => Promise<void> = sleep,
  ) {}

  get status(): RunControllerStatus {
    return this.currentStatus;
  }

  async start(request: RunRequestedMessage): Promise<void> {
    if (this.activeRunId !== null) {
      await this.transport.send(
        envelope({
          type: "run_failed",
          run_id: request.run_id,
          error_code: "payload_rejected",
          detail: "A collection run is already active",
        }),
      ).catch(() => undefined);
      return;
    }
    this.activeRunId = request.run_id;
    this.cancelled = false;
    this.cancellationSignal = createCancellationSignal();
    this.navigationAttempts = 0;
    try {
      this.ensureActive(request);
      await this.transport.send(envelope({ type: "run_started", run_id: request.run_id }));
      await this.collectUntilTarget(request);
    } catch (error) {
      if (this.cancelled) {
        await this.transport.send(
          envelope({ type: "run_cancelled", run_id: request.run_id }),
        ).catch(() => undefined);
        this.setStatus("cancelled", "Сбор отменён");
      } else {
        const failure = toFailure(error);
        await this.fail(request.run_id, failure.code, failure.detail);
      }
    } finally {
      this.cancellationSignal.resolve();
      await this.browser.cancel();
      this.activeRunId = null;
      this.cancelled = false;
    }
  }

  async cancel(runId: string): Promise<void> {
    if (this.activeRunId !== runId) {
      return;
    }
    this.cancelled = true;
    this.cancellationSignal.resolve();
    await this.browser.cancel();
  }

  private async collectUntilTarget(request: RunRequestedMessage): Promise<void> {
    const target = request.max_detail_pages;
    const cursors: SearchCursor[] = request.searches.map((definition) => ({
      definition,
      page: 1,
      exhausted: false,
      pageUrls: new Set<string>(),
      resultSets: new Set<string>(),
    }));
    const discoveredIds = new Set<string>();
    let processedCount = 0;
    let detailCount = 0;
    let exhaustionReason: ExhaustionReason = "results_exhausted";

    while (processedCount < target && cursors.some((cursor) => !cursor.exhausted)) {
      let madeProgress = false;
      for (const cursor of cursors) {
        if (processedCount >= target) {
          break;
        }
        if (cursor.exhausted) {
          continue;
        }
        if (
          cursor.page > MAX_SEARCH_PAGES_PER_DEFINITION ||
          this.navigationAttempts >= MAX_NAVIGATION_BUDGET
        ) {
          exhaustionReason = "request_budget_exhausted";
          cursor.exhausted = true;
          continue;
        }

        this.ensureActive(request);
        const pageSearch = withPage(cursor.definition, cursor.page);
        this.setStatus(
          "search",
          `Поиск ${cursor.definition.search_id}, страница ${cursor.page}; ` +
            `проверено ${processedCount} из ${target}`,
        );
        const attempt = await this.collectWithBackoff(
          () => this.browser.collectSearch(pageSearch, request.navigation_timeout_ms),
          request,
        );
        if (!attempt.collected) {
          exhaustionReason = "request_budget_exhausted";
          cursor.exhausted = true;
          continue;
        }
        const searchPage = requireSearchPage(attempt.value, cursor.definition.search_id);
        const pageUrl = normalizedPageUrl(searchPage.page_url);
        const resultSet = resultSetKey(searchPage.listings);
        if (
          searchPage.listings.length === 0 ||
          cursor.pageUrls.has(pageUrl) ||
          cursor.resultSets.has(resultSet)
        ) {
          cursor.exhausted = true;
          continue;
        }
        cursor.pageUrls.add(pageUrl);
        cursor.resultSets.add(resultSet);
        madeProgress = true;

        for (const listing of searchPage.listings) {
          this.ensureActive(request);
          if (processedCount >= target) {
            break;
          }
          if (discoveredIds.has(listing.listing_id)) {
            continue;
          }
          discoveredIds.add(listing.listing_id);
          const disposition = await this.transport.submitSummary(
            envelope({
              type: "listing_summary",
              run_id: request.run_id,
              search_id: cursor.definition.search_id,
              parser_contract_version: searchPage.parser_contract_version,
              observed_at: searchPage.observed_at,
              listing,
            }),
            request.navigation_timeout_ms,
          );
          if (disposition.listing_id !== listing.listing_id) {
            throw new BrowserCollectionError(
              "listing_identity_mismatch",
              "Desktop replied for a different listing",
            );
          }
          if (!disposition.needs_detail) {
            continue;
          }

          const detailResult = await this.collectOneDetail(listing, request);
          if (detailResult === null) {
            continue;
          }
          const accepted = await this.transport.submitDetail(
            detailMessage(request.run_id, detailResult),
            request.navigation_timeout_ms,
          );
          if (accepted.listing_id !== listing.listing_id) {
            throw new BrowserCollectionError(
              "listing_identity_mismatch",
              "Desktop accepted a different listing",
            );
          }
          detailCount += 1;
          if (accepted.counts_toward_limit) {
            processedCount += 1;
          }
          await this.transport.send(
            envelope({
              type: "run_progress",
              run_id: request.run_id,
              phase: "detail",
              completed: processedCount,
              total: target,
            }),
          );
          if (processedCount < target) {
            await this.politeDelay(request.minimum_delay_ms, request);
          }
        }
        cursor.page += 1;
        if (processedCount < target && !cursor.exhausted) {
          await this.politeDelay(request.minimum_delay_ms, request);
        }
      }
      if (!madeProgress && cursors.every((cursor) => cursor.exhausted)) {
        break;
      }
    }

    this.ensureActive(request);
    if (processedCount >= target) {
      exhaustionReason = "target_reached";
    } else if (this.navigationAttempts >= MAX_NAVIGATION_BUDGET) {
      exhaustionReason = "request_budget_exhausted";
    }
    await this.transport.send(
      envelope({
        type: "run_completed",
        run_id: request.run_id,
        discovered_count: discoveredIds.size,
        detail_count: detailCount,
        processed_count: processedCount,
        target_count: target,
        exhaustion_reason: exhaustionReason,
      }),
    );
    const reason =
      exhaustionReason === "target_reached"
        ? "цель достигнута"
        : exhaustionReason === "results_exhausted"
          ? "доступная выдача исчерпана"
          : "достигнут защитный лимит запросов";
    this.setStatus("completed", `Запрошено: ${target}. Проверено: ${processedCount}. Причина: ${reason}`);
  }

  private async collectOneDetail(
    summary: ListingSummaryRecord,
    request: RunRequestedMessage,
  ): Promise<ListingDetailRecord | null> {
    this.setStatus(
      "detail",
      `Проверка ${summary.listing_id}; целевой лимит ${request.max_detail_pages}`,
    );
    try {
      const attempt = await this.collectWithBackoff(
        () => this.browser.collectDetail(summary.listing_url, request.navigation_timeout_ms),
        request,
      );
      if (!attempt.collected) {
        return null;
      }
      return requireDetailPage(attempt.value, summary.listing_id);
    } catch (error) {
      if (
        error instanceof BrowserCollectionError &&
        (RETRYABLE_NAVIGATION_CODES.has(error.code) || error.code === "listing_removed")
      ) {
        return null;
      }
      throw error;
    }
  }

  private async collectWithBackoff<T>(
    operation: () => Promise<T>,
    request: RunRequestedMessage,
  ): Promise<CollectionAttempt<T>> {
    let lastError: unknown;
    for (let attempt = 1; attempt <= MAX_NAVIGATION_ATTEMPTS; attempt += 1) {
      this.ensureActive(request);
      if (this.navigationAttempts >= MAX_NAVIGATION_BUDGET) {
        return { collected: false };
      }
      this.navigationAttempts += 1;
      try {
        return { collected: true, value: await operation() };
      } catch (error) {
        lastError = error;
        if (!(error instanceof BrowserCollectionError) || !RETRYABLE_NAVIGATION_CODES.has(error.code)) {
          throw error;
        }
        if (attempt < MAX_NAVIGATION_ATTEMPTS && this.navigationAttempts < MAX_NAVIGATION_BUDGET) {
          await this.politeDelay(
            Math.max(request.minimum_delay_ms, 1_000 * 2 ** (attempt - 1)),
            request,
          );
        }
      }
    }
    throw lastError;
  }

  private async politeDelay(milliseconds: number, request: RunRequestedMessage): Promise<void> {
    if (milliseconds <= 0) {
      return;
    }
    this.ensureActive(request);
    await Promise.race([this.delay(milliseconds), this.cancellationSignal.promise]);
    this.ensureActive(request);
  }

  private ensureActive(request: RunRequestedMessage): void {
    if (this.cancelled) {
      throw new Error("Collection run was cancelled");
    }
    if (this.now() >= Date.parse(request.deadline)) {
      throw new BrowserCollectionError("navigation_timeout", "Collection deadline expired");
    }
  }

  private async fail(runId: string, code: CollectorErrorCode, failureDetail: string): Promise<void> {
    this.setStatus("failed", failureDetail);
    await this.transport.send(
      envelope({
        type: "run_failed",
        run_id: runId,
        error_code: code,
        detail: failureDetail.slice(0, 512) || "Collection failed",
      }),
    ).catch(() => undefined);
  }

  private setStatus(phase: RunControllerStatus["phase"], statusDetail: string): void {
    this.currentStatus = { runId: this.activeRunId, phase, detail: statusDetail };
  }
}

function requireSearchPage(value: unknown, searchId: string): SearchPageExtraction {
  if (
    typeof value !== "object" ||
    value === null ||
    Reflect.get(value, "kind") !== "search" ||
    Reflect.get(value, "source_search_id") !== searchId
  ) {
    throw new BrowserCollectionError(
      "listing_identity_mismatch",
      "OLX search extraction does not match the requested search",
    );
  }
  return value as SearchPageExtraction;
}

function requireDetailPage(value: unknown, listingId: string): ListingDetailRecord {
  if (
    typeof value !== "object" ||
    value === null ||
    Reflect.get(value, "kind") !== "detail" ||
    Reflect.get(value, "listing_id") !== listingId
  ) {
    throw new BrowserCollectionError(
      "listing_identity_mismatch",
      "OLX detail extraction does not match its search result",
    );
  }
  return value as ListingDetailRecord;
}

function detailMessage(runId: string, detail: ListingDetailRecord): ListingDetailMessage {
  const { kind: _kind, parser_contract_version, observed_at, ...listing } = detail;
  return envelope({
    type: "listing_detail",
    run_id: runId,
    parser_contract_version,
    observed_at,
    listing,
  });
}

function withPage(search: SearchDefinition, page: number): SearchDefinition {
  const url = new URL(search.url);
  if (page <= 1) {
    url.searchParams.delete("page");
  } else {
    url.searchParams.set("page", String(page));
  }
  return { search_id: search.search_id, url: url.href };
}

function normalizedPageUrl(raw: string): string {
  const url = new URL(raw);
  url.hash = "";
  return url.href;
}

function resultSetKey(listings: ListingSummaryRecord[]): string {
  return listings.map((listing) => listing.listing_id).sort().join("|");
}

function toFailure(error: unknown): { code: CollectorErrorCode; detail: string } {
  if (error instanceof BrowserCollectionError) {
    return { code: error.code, detail: error.message };
  }
  return {
    code: "payload_rejected",
    detail: error instanceof Error ? error.message : "Collection failed",
  };
}

function sleep(milliseconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function createCancellationSignal(): { promise: Promise<void>; resolve: () => void } {
  let resolveSignal: () => void = () => undefined;
  const promise = new Promise<void>((resolve) => {
    resolveSignal = resolve;
  });
  return { promise, resolve: resolveSignal };
}
