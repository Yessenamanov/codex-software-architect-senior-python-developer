import {
  BrowserCollectionError,
  type BrowserCollector,
} from "./browser_collector.js";
import type {
  ClientRunMessage,
  CollectorErrorCode,
  ListingAcceptedMessage,
  ListingDetailMessage,
  ListingDispositionMessage,
  ListingSummaryMessage,
  RunRequestedMessage,
} from "./protocol.js";
import { envelope } from "./protocol.js";
import type {
  ListingDetailRecord,
  ListingSummaryRecord,
  SearchPageExtraction,
} from "./olx_extractor.js";

const MAX_NAVIGATION_ATTEMPTS = 3;

type CollectionAttempt<T> =
  | { collected: true; value: T }
  | { collected: false };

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
  private navigationBudget = 0;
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
    this.navigationBudget = request.searches.length + request.max_detail_pages;
    try {
      this.ensureActive(request);
      await this.transport.send(envelope({ type: "run_started", run_id: request.run_id }));
      const detailQueue: ListingSummaryRecord[] = [];
      const discoveredIds = new Set<string>();

      for (let index = 0; index < request.searches.length; index += 1) {
        this.ensureActive(request);
        const search = request.searches[index];
        if (search === undefined) {
          throw new Error("Run search index is invalid");
        }
        this.setStatus("search", `Поиск ${index + 1} из ${request.searches.length}`);
        const attempt = await this.collectWithBackoff(
          () => this.browser.collectSearch(search, request.navigation_timeout_ms),
          request,
          request.searches.length - index - 1,
        );
        if (!attempt.collected) {
          throw new BrowserCollectionError(
            "navigation_timeout",
            "Navigation budget was exhausted before all searches completed",
          );
        }
        const extraction = attempt.value;
        const searchPage = requireSearchPage(extraction, search.search_id);
        for (const listing of searchPage.listings) {
          this.ensureActive(request);
          discoveredIds.add(listing.listing_id);
          const disposition = await this.transport.submitSummary(
            envelope({
              type: "listing_summary",
              run_id: request.run_id,
              search_id: search.search_id,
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
          if (
            disposition.needs_detail &&
            detailQueue.length < request.max_detail_pages &&
            !detailQueue.some((item) => item.listing_id === listing.listing_id)
          ) {
            detailQueue.push(listing);
          }
        }
        await this.transport.send(
          envelope({
            type: "run_progress",
            run_id: request.run_id,
            phase: "search",
            completed: index + 1,
            total: request.searches.length,
          }),
        );
        if (index + 1 < request.searches.length) {
          await this.politeDelay(request.minimum_delay_ms, request);
        }
      }

      let acceptedDetails = 0;
      if (detailQueue.length > 0) {
        await this.politeDelay(request.minimum_delay_ms, request);
      }
      for (let index = 0; index < detailQueue.length; index += 1) {
        this.ensureActive(request);
        const summary = detailQueue[index];
        if (summary === undefined) {
          throw new Error("Detail queue index is invalid");
        }
        this.setStatus("detail", `Объявление ${index + 1} из ${detailQueue.length}`);
        const attempt = await this.collectWithBackoff(
          () => this.browser.collectDetail(summary.listing_url, request.navigation_timeout_ms),
          request,
        );
        if (!attempt.collected) {
          break;
        }
        const extraction = attempt.value;
        const detail = requireDetailPage(extraction, summary.listing_id);
        const accepted = await this.transport.submitDetail(
          detailMessage(request.run_id, detail),
          request.navigation_timeout_ms,
        );
        if (accepted.listing_id !== summary.listing_id) {
          throw new BrowserCollectionError(
            "listing_identity_mismatch",
            "Desktop accepted a different listing",
          );
        }
        acceptedDetails += 1;
        await this.transport.send(
          envelope({
            type: "run_progress",
            run_id: request.run_id,
            phase: "detail",
            completed: index + 1,
            total: detailQueue.length,
          }),
        );
        if (index + 1 < detailQueue.length) {
          await this.politeDelay(request.minimum_delay_ms, request);
        }
      }

      this.ensureActive(request);
      await this.transport.send(
        envelope({
          type: "run_completed",
          run_id: request.run_id,
          discovered_count: discoveredIds.size,
          detail_count: acceptedDetails,
        }),
      );
      this.setStatus("completed", `Найдено: ${discoveredIds.size}, обновлено: ${acceptedDetails}`);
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

  private async collectWithBackoff<T>(
    operation: () => Promise<T>,
    request: RunRequestedMessage,
    reservedAttempts = 0,
  ): Promise<CollectionAttempt<T>> {
    let lastError: unknown;
    for (let attempt = 1; attempt <= MAX_NAVIGATION_ATTEMPTS; attempt += 1) {
      this.ensureActive(request);
      if (!this.consumeNavigationAttempt(reservedAttempts)) {
        return { collected: false };
      }
      try {
        return { collected: true, value: await operation() };
      } catch (error) {
        lastError = error;
        if (!(error instanceof BrowserCollectionError) || error.code !== "navigation_timeout") {
          throw error;
        }
        if (
          attempt < MAX_NAVIGATION_ATTEMPTS &&
          this.navigationBudget - this.navigationAttempts > reservedAttempts
        ) {
          await this.politeDelay(
            Math.max(request.minimum_delay_ms, 1_000 * 2 ** (attempt - 1)),
            request,
          );
        }
      }
    }
    throw lastError;
  }

  private consumeNavigationAttempt(reservedAttempts: number): boolean {
    if (this.navigationBudget - this.navigationAttempts <= reservedAttempts) {
      return false;
    }
    this.navigationAttempts += 1;
    return true;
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
