import type { ListingDetailRecord, ListingSummaryRecord } from "./olx_extractor.js";

export const PROTOCOL_VERSION = "2.1" as const;
export const CLIENT_VERSION = "0.2.4" as const;
export const COLLECTOR_CONTRACT_VERSION = "summary-detail-plan-v2" as const;
export const COLLECTOR_BUILD_ID = "cookie-fresh-collector-0.2.4-plan-v2" as const;
export const COLLECTOR_CAPABILITIES = ["summary_phase", "ordered_detail_plan", "multi_page_discovery", "skippable_detail", "private_scope_verified", "separate_budgets"] as const;
export const SERVER_URL = "ws://127.0.0.1:17654" as const;

export type CollectorErrorCode =
  | "desktop_unavailable"
  | "authentication_failed"
  | "protocol_incompatible"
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
  | "payload_rejected"
  | "run_cancelled"
  | "private_scope_unverified"
  | "seller_scope_mismatch";

export type ExhaustionReason =
  | "target_reached"
  | "results_exhausted"
  | "request_budget_exhausted"
  | "time_budget_reached";

interface Message {
  protocol_version: typeof PROTOCOL_VERSION;
  request_id: string;
}

interface RunMessage extends Message {
  run_id: string;
}

export interface HelloMessage extends Message {
  type: "hello";
  extension_id: string;
  client_version: typeof CLIENT_VERSION;
  collector_contract_version: typeof COLLECTOR_CONTRACT_VERSION;
  client_build_id: typeof COLLECTOR_BUILD_ID;
  capabilities: string[];
  token: string;
}

export interface PingMessage extends Message {
  type: "ping";
}

export interface HelloAckMessage extends Message {
  type: "hello_ack";
  server_version: string;
}

export interface PongMessage extends Message {
  type: "pong";
}

export interface SearchDefinition {
  search_id: string;
  url: string;
}

export interface RunRequestedMessage extends RunMessage {
  type: "run_requested";
  searches: SearchDefinition[];
  deadline: string;
  target_processed_count: number;
  max_detail_attempts: number;
  max_search_pages: number;
  backfill_start_page: number;
  navigation_timeout_ms: number;
  inter_detail_delay_ms: number;
}

export interface CancelRunMessage extends RunMessage {
  type: "cancel_run";
}

export interface SummaryAckMessage extends RunMessage {
  type: "summary_ack";
  reply_to: string;
  listing_id: string;
  candidate_count: number;
}

export interface DetailPlanMessage extends RunMessage {
  type: "detail_plan";
  reply_to: string;
  listing_ids: string[];
  target_processed_count: number;
  max_detail_attempts: number;
}

export interface ListingAcceptedMessage extends RunMessage {
  type: "listing_accepted";
  reply_to: string;
  listing_id: string;
  is_new_listing: boolean;
  created_snapshot: boolean;
  price_changed: boolean;
  counts_toward_limit: boolean;
}

export type ServerMessage =
  | HelloAckMessage
  | PongMessage
  | RunRequestedMessage
  | CancelRunMessage
  | SummaryAckMessage
  | DetailPlanMessage
  | ListingAcceptedMessage
  | DetailSkippedAckMessage;

export interface DetailSkippedAckMessage extends RunMessage {
  type: "detail_skipped_ack";
  reply_to: string;
  listing_id: string;
}

export interface DetailSkippedMessage extends RunMessage {
  type: "detail_skipped";
  listing_id: string;
  reason: "listing_removed" | "navigation_unavailable";
  result_code: "listing_removed" | "navigation_timeout" | "navigation_error" | "tab_closed" | "content_script_unavailable";
  navigation_attempt_count: number;
}

export interface DetailAttemptStartedMessage extends RunMessage {
  type: "detail_attempt_started";
  listing_id: string;
  attempt_number: number;
}

export interface SellerScopeMismatchMessage extends RunMessage {
  type: "seller_scope_mismatch";
  listing_id: string;
}

export interface SearchPageVerifiedMessage extends RunMessage {
  type: "search_page_verified";
  search_id: string;
  page_number: number;
  page_url: string;
  private_active: true;
  business_active: false;
  all_active: false;
}

export interface SearchPageCompleteMessage extends RunMessage {
  type: "search_page_complete";
  page_number: number;
  discovered_count: number;
  has_next_page: boolean;
}

export interface RunStartedMessage extends RunMessage {
  type: "run_started";
}

export interface ListingSummaryMessage extends RunMessage {
  type: "listing_summary";
  search_id: string;
  parser_contract_version: string;
  observed_at: string;
  listing: ListingSummaryRecord;
}

export interface SummaryPhaseCompleteMessage extends RunMessage {
  type: "summary_phase_complete";
  discovered_count: number;
}

export interface ListingDetailMessage extends RunMessage {
  type: "listing_detail";
  parser_contract_version: string;
  observed_at: string;
  listing: Omit<ListingDetailRecord, "kind" | "parser_contract_version" | "observed_at">;
  navigation_attempt_count: number;
}

export interface RunCounters extends RunMessage {
  search_pages_scanned: number;
  summaries_discovered: number;
  candidate_count: number;
  planned_count: number;
  detail_attempt_count: number;
  detail_accepted_count: number;
  detail_skipped_count: number;
  processed_count: number;
  target_processed_count: number;
}

export interface RunProgressMessage extends RunCounters {
  type: "run_progress";
  phase: "summary" | "detail" | "ingestion";
}

export interface RunCompletedMessage extends RunCounters {
  type: "run_completed";
  exhaustion_reason: ExhaustionReason;
}

export interface RunFailedMessage extends RunMessage {
  type: "run_failed";
  error_code: CollectorErrorCode;
  detail: string;
}

export interface RunCancelledMessage extends RunMessage {
  type: "run_cancelled";
}

export type ClientRunMessage =
  | RunStartedMessage
  | ListingSummaryMessage
  | SummaryPhaseCompleteMessage
  | ListingDetailMessage
  | DetailSkippedMessage
  | DetailAttemptStartedMessage
  | SellerScopeMismatchMessage
  | SearchPageVerifiedMessage
  | SearchPageCompleteMessage
  | RunProgressMessage
  | RunCompletedMessage
  | RunFailedMessage
  | RunCancelledMessage;

export function buildHello(
  extensionId: string,
  clientVersion: string,
  token: string,
  requestId = crypto.randomUUID(),
): HelloMessage {
  if (!/^[a-p]{32}$/.test(extensionId)) {
    throw new Error("Invalid Chrome extension ID");
  }
  if (token.length < 32) {
    throw new Error("Pairing token is too short");
  }
  if (clientVersion !== CLIENT_VERSION) {
    throw new Error("Incompatible collector client version");
  }
  return {
    type: "hello",
    protocol_version: PROTOCOL_VERSION,
    request_id: requestId,
    extension_id: extensionId,
    client_version: clientVersion,
    collector_contract_version: COLLECTOR_CONTRACT_VERSION,
    client_build_id: COLLECTOR_BUILD_ID,
    capabilities: [...COLLECTOR_CAPABILITIES],
    token,
  };
}

export function envelope<T extends object>(
  message: T,
  requestId = crypto.randomUUID(),
): T & Message {
  return { ...message, protocol_version: PROTOCOL_VERSION, request_id: requestId };
}

export function parseServerMessage(raw: string): ServerMessage {
  const value: unknown = JSON.parse(raw);
  const message = baseMessage(value);
  switch (message.type) {
    case "hello_ack":
      requireOnlyKeys(message, "type", "protocol_version", "request_id", "server_version");
      requireBoundedString(message, "server_version", 32);
      return message as unknown as HelloAckMessage;
    case "pong":
      requireOnlyKeys(message, "type", "protocol_version", "request_id");
      return message as unknown as PongMessage;
    case "cancel_run":
      requireOnlyKeys(message, "type", "protocol_version", "request_id", "run_id");
      requireRunId(message);
      return message as unknown as CancelRunMessage;
    case "summary_ack":
      requireOnlyKeys(
        message,
        "type",
        "protocol_version",
        "request_id",
        "run_id",
        "reply_to",
        "listing_id",
        "candidate_count",
      );
      requireRunId(message);
      requireBoundedString(message, "reply_to", 128);
      requireBoundedString(message, "listing_id", 64);
      boundedInteger(message, "candidate_count", 0, 10_000);
      return message as unknown as SummaryAckMessage;
    case "detail_skipped_ack":
      requireOnlyKeys(message, "type", "protocol_version", "request_id", "run_id", "reply_to", "listing_id");
      requireRunId(message);
      requireBoundedString(message, "reply_to", 128);
      requireBoundedString(message, "listing_id", 64);
      return message as unknown as DetailSkippedAckMessage;
    case "detail_plan":
      requireOnlyKeys(message, "type", "protocol_version", "request_id", "run_id", "reply_to", "listing_ids", "target_processed_count", "max_detail_attempts");
      requireRunId(message);
      requireBoundedString(message, "reply_to", 128);
      const detailBudget = boundedInteger(message, "max_detail_attempts", 1, 202);
      boundedInteger(message, "target_processed_count", 1, 100);
      if (!Array.isArray(message.listing_ids) || message.listing_ids.length > detailBudget) {
        throw new Error("Invalid collector detail plan");
      }
      for (const id of message.listing_ids) {
        if (typeof id !== "string" || !/^[A-Za-z0-9]{1,64}$/u.test(id)) {
          throw new Error("Invalid collector detail plan ID");
        }
      }
      if (new Set(message.listing_ids).size !== message.listing_ids.length) {
        throw new Error("Duplicate collector detail plan ID");
      }
      return message as unknown as DetailPlanMessage;
    case "listing_accepted":
      requireOnlyKeys(
        message,
        "type",
        "protocol_version",
        "request_id",
        "run_id",
        "reply_to",
        "listing_id",
        "is_new_listing",
        "created_snapshot",
        "price_changed",
        "counts_toward_limit",
      );
      requireRunId(message);
      requireBoundedString(message, "reply_to", 128);
      requireBoundedString(message, "listing_id", 64);
      requireBoolean(message, "is_new_listing");
      requireBoolean(message, "created_snapshot");
      requireBoolean(message, "price_changed");
      requireBoolean(message, "counts_toward_limit");
      return message as unknown as ListingAcceptedMessage;
    case "run_requested":
      return parseRunRequested(message);
    default:
      throw new Error("Unknown collector server message");
  }
}

function parseRunRequested(message: Record<string, unknown>): RunRequestedMessage {
  requireOnlyKeys(
    message,
    "type",
    "protocol_version",
    "request_id",
    "run_id",
    "searches",
    "deadline",
    "target_processed_count",
    "max_detail_attempts",
    "max_search_pages",
    "backfill_start_page",
    "navigation_timeout_ms",
    "inter_detail_delay_ms",
  );
  requireRunId(message);
  const rawDeadline = requireString(message, "deadline");
  const deadline = Date.parse(rawDeadline);
  if (!Number.isFinite(deadline) || !/(?:Z|[+-]\d{2}:\d{2})$/u.test(rawDeadline)) {
    throw new Error("Invalid run deadline");
  }
  const searches = message.searches;
  if (!Array.isArray(searches) || searches.length !== 1) {
    throw new Error("Invalid run searches");
  }
  for (const search of searches) {
    if (!isRecord(search)) {
      throw new Error("Invalid run search");
    }
    requireBoundedString(search, "search_id", 64);
    requireOnlyKeys(search, "search_id", "url");
    const rawUrl = requireBoundedString(search, "url", 2048);
    const url = new URL(rawUrl);
    if (url.protocol !== "https:" || url.hostname !== "www.olx.kz" || url.username || url.password) {
      throw new Error("Invalid OLX search origin");
    }
    if (url.searchParams.getAll("search[private_business]").join(",") !== "private") {
      throw new Error("OLX private search scope is required");
    }
  }
  const target = boundedInteger(message, "target_processed_count", 1, 100);
  const attempts = boundedInteger(message, "max_detail_attempts", 1, 202);
  if (attempts < target) throw new Error("Detail attempt budget is below processed target");
  boundedInteger(message, "max_search_pages", 1, 12);
  boundedInteger(message, "backfill_start_page", 2, 10_000);
  boundedInteger(message, "navigation_timeout_ms", 5_000, 120_000);
  boundedInteger(message, "inter_detail_delay_ms", 0, 300_000);
  return message as unknown as RunRequestedMessage;
}

function baseMessage(value: unknown): Record<string, unknown> {
  if (!isRecord(value) || value.protocol_version !== PROTOCOL_VERSION) {
    throw new Error("Incompatible collector protocol");
  }
  requireBoundedString(value, "request_id", 128);
  requireString(value, "type");
  return value;
}

function requireRunId(value: Record<string, unknown>): string {
  const runId = requireString(value, "run_id");
  if (!/^[A-Za-z0-9._-]{1,64}$/.test(runId)) {
    throw new Error("Invalid collector run ID");
  }
  return runId;
}

function requireString(value: Record<string, unknown>, key: string): string {
  const candidate = value[key];
  if (typeof candidate !== "string" || candidate.length === 0) {
    throw new Error(`Invalid collector field: ${key}`);
  }
  return candidate;
}

function requireBoundedString(
  value: Record<string, unknown>,
  key: string,
  maximumLength: number,
): string {
  const candidate = requireString(value, key);
  if (candidate.length > maximumLength) {
    throw new Error(`Invalid collector field: ${key}`);
  }
  return candidate;
}

function requireBoolean(value: Record<string, unknown>, key: string): boolean {
  const candidate = value[key];
  if (typeof candidate !== "boolean") {
    throw new Error(`Invalid collector field: ${key}`);
  }
  return candidate;
}

function boundedInteger(
  value: Record<string, unknown>,
  key: string,
  minimum: number,
  maximum: number,
): number {
  const candidate = value[key];
  if (!Number.isInteger(candidate) || (candidate as number) < minimum || (candidate as number) > maximum) {
    throw new Error(`Invalid collector field: ${key}`);
  }
  return candidate as number;
}

function requireOnlyKeys(value: Record<string, unknown>, ...allowed: string[]): void {
  const allowedKeys = new Set(allowed);
  if (Object.keys(value).some((key) => !allowedKeys.has(key))) {
    throw new Error("Collector message contains unknown fields");
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
