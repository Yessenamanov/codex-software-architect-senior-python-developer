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
  SummaryAckMessage,
  DetailPlanMessage,
  ListingSummaryMessage,
  SummaryPhaseCompleteMessage,
  RunRequestedMessage,
} from "./protocol.js";
import { envelope } from "./protocol.js";
import type {
  ListingDetailRecord,
  ListingSummaryRecord,
  SearchPageExtraction,
} from "./olx_extractor.js";

const MAX_NAVIGATION_ATTEMPTS = 3;
const MAX_NAVIGATION_BUDGET = 512;
const RETRYABLE_NAVIGATION_CODES = new Set<CollectorErrorCode>([
  "navigation_timeout",
  "navigation_error",
  "tab_closed",
  "content_script_unavailable",
]);

type CollectionAttempt<T> =
  | { collected: true; value: T }
  | { collected: false };

export interface CollectorRunTransport {
  send(message: ClientRunMessage): Promise<void>;
  submitSummary(message: ListingSummaryMessage, timeoutMs: number): Promise<SummaryAckMessage>;
  requestDetailPlan(message: SummaryPhaseCompleteMessage, timeoutMs: number): Promise<DetailPlanMessage>;
  submitDetail(message: ListingDetailMessage, timeoutMs: number): Promise<ListingAcceptedMessage>;
}

export interface RunControllerStatus {
  runId: string | null;
  phase: "idle" | "summary" | "detail" | "completed" | "failed" | "cancelled";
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
      await this.collectSummaryThenDetail(request);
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

  private async collectSummaryThenDetail(request: RunRequestedMessage): Promise<void> {
    // The provisional external envelope permits one selected search page per run.
    const search = request.searches[0];
    if (request.searches.length !== 1 || search === undefined) {
      throw new Error("Exactly one search is permitted per run");
    }
    const summaries = new Map<string, ListingSummaryRecord>();
    let processedCount = 0;
    let detailCount = 0;
    let exhaustionReason: ExhaustionReason = "results_exhausted";
    this.ensureActive(request);
    this.setStatus("summary", `Поиск ${search.search_id}; сбор кратких карточек`);
    const attempt = await this.collectWithBackoff(
      () => this.browser.collectSearch(search, request.navigation_timeout_ms), request,
    );
    if (attempt.collected) {
      const searchPage = requireSearchPage(attempt.value, search.search_id);
      for (const listing of searchPage.listings) {
        this.ensureActive(request);
        const previous = summaries.get(listing.listing_id);
        if (previous !== undefined) {
          if (previous.listing_url !== listing.listing_url) {
            throw new BrowserCollectionError("listing_identity_mismatch", "One listing ID has multiple URLs");
          }
          continue;
        }
        const acknowledgement = await this.transport.submitSummary(envelope({
          type: "listing_summary", run_id: request.run_id, search_id: search.search_id,
          parser_contract_version: searchPage.parser_contract_version,
          observed_at: searchPage.observed_at, listing,
        }), request.navigation_timeout_ms);
        if (acknowledgement.listing_id !== listing.listing_id) {
          throw new BrowserCollectionError("listing_identity_mismatch", "Desktop acknowledged a different listing");
        }
        summaries.set(listing.listing_id, listing);
        await this.transport.send(envelope({
          type: "run_progress", run_id: request.run_id, phase: "summary",
          discovered_count: summaries.size, planned_count: 0, detail_count: 0,
          processed_count: 0, detail_budget: request.max_detail_pages,
        }));
      }
    }
    const plan = await Promise.race([
      this.transport.requestDetailPlan(envelope({
        type: "summary_phase_complete", run_id: request.run_id, discovered_count: summaries.size,
      }), request.navigation_timeout_ms),
      this.cancellationSignal.promise.then(() => { throw new Error("Collection run was cancelled"); }),
    ]);
    this.ensureActive(request);
    if (plan.run_id !== request.run_id || plan.detail_budget !== request.max_detail_pages ||
        plan.listing_ids.length > request.max_detail_pages ||
        new Set(plan.listing_ids).size !== plan.listing_ids.length ||
        plan.listing_ids.some((id) => !summaries.has(id))) {
      throw new Error("Desktop sent an invalid detail plan");
    }
    for (const id of plan.listing_ids) {
      this.ensureActive(request);
      const listing = summaries.get(id)!;
      await this.politeDelay(request.minimum_delay_ms, request);
      const detailResult = await this.collectOneDetail(listing, request);
      if (detailResult === null) {
        // No skip acknowledgement exists: only the accepted plan prefix may be submitted.
        break;
      }
      const accepted = await this.transport.submitDetail(
        detailMessage(request.run_id, detailResult), request.navigation_timeout_ms,
      );
      if (accepted.listing_id !== id) {
        throw new BrowserCollectionError("listing_identity_mismatch", "Desktop accepted a different listing");
      }
      detailCount += 1;
      if (accepted.counts_toward_limit) {
        processedCount += 1;
      }
      await this.transport.send(envelope({
        type: "run_progress", run_id: request.run_id, phase: "detail",
        discovered_count: summaries.size, planned_count: plan.listing_ids.length,
        detail_count: detailCount, processed_count: processedCount,
        detail_budget: request.max_detail_pages,
      }));
    }
    this.ensureActive(request);
    if (detailCount === plan.listing_ids.length && plan.listing_ids.length === request.max_detail_pages) {
      exhaustionReason = "target_reached";
    } else if (this.navigationAttempts >= MAX_NAVIGATION_BUDGET) {
      exhaustionReason = "request_budget_exhausted";
    }
    await this.transport.send(
      envelope({
        type: "run_completed",
        run_id: request.run_id,
        discovered_count: summaries.size,
        planned_count: plan.listing_ids.length,
        detail_count: detailCount,
        processed_count: processedCount,
        detail_budget: request.max_detail_pages,
        exhaustion_reason: exhaustionReason,
      }),
    );
    const reason =
      exhaustionReason === "target_reached"
        ? "цель достигнута"
        : exhaustionReason === "results_exhausted"
          ? "доступная выдача исчерпана"
          : "достигнут защитный лимит запросов";
    this.setStatus("completed", `Прочитано карточек: ${detailCount} из ${plan.listing_ids.length}. Новых/изменённых: ${processedCount}. Сбор завершён: ${reason}`);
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
