import {
  BrowserCollectionError,
  type BrowserCollector,
} from "./browser_collector.js";
import type {
  ClientRunMessage,
  CollectorErrorCode,
  ExhaustionReason,
  ListingAcceptedMessage,
  DetailSkippedMessage,
  DetailSkippedAckMessage,
  RunCounters,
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
  submitSkip(message: DetailSkippedMessage, timeoutMs: number): Promise<DetailSkippedAckMessage>;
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
    const search = request.searches[0];
    if (request.searches.length !== 1 || search === undefined) throw new Error("Exactly one city search is required");
    const summaries = new Map<string, ListingSummaryRecord>();
    const counters: Omit<RunCounters, "protocol_version" | "request_id"> = {
      run_id: request.run_id, search_pages_scanned: 0, summaries_discovered: 0,
      candidate_count: 0, planned_count: 0, detail_attempt_count: 0,
      detail_accepted_count: 0, detail_skipped_count: 0, processed_count: 0,
      target_processed_count: request.target_processed_count,
    };
    let exhaustionReason: ExhaustionReason = "results_exhausted";
    try {
      for (let index = 0; index < request.max_search_pages; index += 1) {
        this.ensureActive(request);
        const pageNumber = index === 0 ? 1 : request.backfill_start_page + index - 1;
        const pageUrl = new URL(search.url);
        if (pageNumber === 1) pageUrl.searchParams.delete("page");
        else pageUrl.searchParams.set("page", String(pageNumber));
        this.setStatus("summary", `Просмотрено страниц выдачи: ${counters.search_pages_scanned}`);
        const attempt = await this.collectWithBackoff(
          () => this.browser.collectSearch({ ...search, url: pageUrl.href }, this.navigationTimeout(request)), request,
        );
        if (!attempt.collected) { exhaustionReason = "request_budget_exhausted"; break; }
        const page = requireSearchPage(attempt.value, search.search_id);
        if (page.private_active !== true || page.business_active !== false || page.all_active !== false
            || !sameSearchUrl(page.page_url, pageUrl.href)) {
          throw new BrowserCollectionError("private_scope_unverified", "OLX «Частные» или параметры поиска не подтверждены");
        }
        await this.transport.send(envelope({
          type: "search_page_verified", run_id: request.run_id, search_id: search.search_id,
          page_number: pageNumber, page_url: page.page_url,
          private_active: true, business_active: false, all_active: false,
        }));
        for (const listing of page.listings) {
          this.ensureActive(request);
          const previous = summaries.get(listing.listing_id);
          if (previous !== undefined) {
            if (previous.listing_url !== listing.listing_url) {
              throw new BrowserCollectionError("listing_identity_mismatch", "One listing ID has multiple URLs");
            }
            continue;
          }
          const ack = await this.transport.submitSummary(envelope({
            type: "listing_summary", run_id: request.run_id, search_id: search.search_id,
            parser_contract_version: page.parser_contract_version, observed_at: page.observed_at, listing,
          }), request.navigation_timeout_ms);
          if (ack.listing_id !== listing.listing_id) {
            throw new BrowserCollectionError("listing_identity_mismatch", "Desktop acknowledged a different listing");
          }
          summaries.set(listing.listing_id, listing);
          counters.summaries_discovered = summaries.size;
          counters.candidate_count = ack.candidate_count;
        }
        await this.transport.send(envelope({type: "search_page_complete", run_id: request.run_id,
          page_number: pageNumber, discovered_count: summaries.size, has_next_page: page.next_page_url !== null}));
        counters.search_pages_scanned += 1;
        await this.transport.send(envelope({type: "run_progress", phase: "summary", ...counters}));
        if (counters.candidate_count >= request.max_detail_attempts - 2 || page.next_page_url === null) break;
      }
      const plan = await Promise.race([
        this.transport.requestDetailPlan(envelope({type: "summary_phase_complete",
          run_id: request.run_id, discovered_count: summaries.size}), request.navigation_timeout_ms),
        this.cancellationSignal.promise.then(() => { throw new Error("Collection run was cancelled"); }),
      ]);
      this.ensureActive(request);
      if (plan.run_id !== request.run_id || plan.target_processed_count !== request.target_processed_count
          || plan.max_detail_attempts !== request.max_detail_attempts
          || plan.listing_ids.length > request.max_detail_attempts
          || new Set(plan.listing_ids).size !== plan.listing_ids.length
          || plan.listing_ids.some(id => !summaries.has(id))) throw new Error("Desktop sent an invalid detail plan");
      counters.planned_count = plan.listing_ids.length;
      for (const id of plan.listing_ids) {
        this.ensureActive(request);
        if (counters.processed_count >= request.target_processed_count) {
          exhaustionReason = "target_reached"; break;
        }
        if (counters.detail_attempt_count >= request.max_detail_attempts) {
          exhaustionReason = "request_budget_exhausted"; break;
        }
        this.setStatus("detail", `Обработано новых/изменённых: ${counters.processed_count} из ${request.target_processed_count}`);
        await this.politeDelay(request.inter_detail_delay_ms, request);
        let itemAttempts = 0;
        try {
          const detail = await this.collectWithBackoff(async () => {
            if (counters.detail_attempt_count >= request.max_detail_attempts) {
              throw new BrowserCollectionError("navigation_error", "Detail navigation budget reached");
            }
            itemAttempts += 1;
            await this.transport.send(envelope({type: "detail_attempt_started", run_id: request.run_id,
              listing_id: id, attempt_number: itemAttempts}));
            counters.detail_attempt_count += 1;
            return await this.browser.collectDetail(summaries.get(id)!.listing_url, this.navigationTimeout(request));
          }, request, () => counters.detail_attempt_count < request.max_detail_attempts);
          if (!detail.collected) { exhaustionReason = "request_budget_exhausted"; break; }
          const record = requireDetailPage(detail.value, id);
          if (record.seller_account_type === "business") {
            await this.transport.send(envelope({type: "seller_scope_mismatch", run_id: request.run_id, listing_id: id}));
            throw new BrowserCollectionError("seller_scope_mismatch", "OLX вернул бизнес-продавца в выдаче «Частные»");
          }
          const accepted = await this.transport.submitDetail(
            {...detailMessage(request.run_id, record), navigation_attempt_count: itemAttempts}, request.navigation_timeout_ms,
          );
          if (accepted.listing_id !== id) throw new BrowserCollectionError("listing_identity_mismatch", "Desktop accepted a different listing");
          counters.detail_accepted_count += 1;
          if (accepted.counts_toward_limit) counters.processed_count += 1;
        } catch (error) {
          this.ensureActive(request);
          if (!(error instanceof BrowserCollectionError)
              || !(RETRYABLE_NAVIGATION_CODES.has(error.code) || error.code === "listing_removed")) throw error;
          const code = error.code as DetailSkippedMessage["result_code"];
          const ack = await this.transport.submitSkip(envelope({type: "detail_skipped", run_id: request.run_id,
            listing_id: id, reason: code === "listing_removed" ? "listing_removed" : "navigation_unavailable",
            result_code: code, navigation_attempt_count: itemAttempts}), request.navigation_timeout_ms);
          if (ack.listing_id !== id) throw new BrowserCollectionError("listing_identity_mismatch", "Desktop skipped a different listing");
          counters.detail_skipped_count += 1;
        }
        await this.transport.send(envelope({type: "run_progress", phase: "detail", ...counters}));
      }
      if (counters.processed_count >= request.target_processed_count) exhaustionReason = "target_reached";
    } catch (error) {
      if (!(error instanceof RunTimeBudgetReached)) throw error;
      exhaustionReason = "time_budget_reached";
    }
    await this.transport.send(envelope({type: "run_completed", ...counters, exhaustion_reason: exhaustionReason}));
    const reason = exhaustionReason === "target_reached" ? "цель достигнута"
      : exhaustionReason === "time_budget_reached" ? "время закончилось, продолжим в следующем запуске"
      : exhaustionReason === "results_exhausted" ? "доступная выдача исчерпана" : "достигнут защитный лимит запросов";
    this.setStatus("completed", `Обработано новых/изменённых: ${counters.processed_count} из ${request.target_processed_count}. Просмотрено страниц выдачи: ${counters.search_pages_scanned}. Сбор завершён: ${reason}`);
  }

  private navigationTimeout(request: RunRequestedMessage): number {
    this.ensureActive(request);
    return Math.max(1, Math.min(request.navigation_timeout_ms, Date.parse(request.deadline) - this.now()));
  }

  private async collectWithBackoff<T>(
    operation: () => Promise<T>,
    request: RunRequestedMessage,
    budgetAvailable: () => boolean = () => true,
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
        this.ensureActive(request);
        lastError = error;
        if (!(error instanceof BrowserCollectionError) || !RETRYABLE_NAVIGATION_CODES.has(error.code)) {
          throw error;
        }
        if (!budgetAvailable()) break;
        if (attempt < MAX_NAVIGATION_ATTEMPTS && this.navigationAttempts < MAX_NAVIGATION_BUDGET) {
          await this.politeDelay(
            5_000 * 2 ** (attempt - 1),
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
    await Promise.race([this.delay(Math.min(milliseconds, Date.parse(request.deadline) - this.now())), this.cancellationSignal.promise]);
    this.ensureActive(request);
  }

  private ensureActive(request: RunRequestedMessage): void {
    if (this.cancelled) {
      throw new Error("Collection run was cancelled");
    }
    if (this.now() >= Date.parse(request.deadline)) {
      throw new RunTimeBudgetReached();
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
    navigation_attempt_count: 1,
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

class RunTimeBudgetReached extends Error {}

function sameSearchUrl(actual: string, expected: string): boolean {
  const left = new URL(actual); const right = new URL(expected);
  left.searchParams.sort(); right.searchParams.sort();
  return left.href === right.href;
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
