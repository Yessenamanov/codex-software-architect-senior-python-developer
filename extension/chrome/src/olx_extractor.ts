export const OLX_PARSER_CONTRACT_VERSION = "olx.kz-2026-10-03.1" as const;

export type ExtractionErrorCode =
  | "access_denied"
  | "captcha_required"
  | "login_required"
  | "listing_removed"
  | "selector_contract_changed"
  | "listing_identity_mismatch"
  | "private_scope_unverified"
  | "seller_scope_mismatch";

export class ExtractionError extends Error {
  constructor(
    readonly code: ExtractionErrorCode,
    message: string,
    readonly domPending = false,
  ) {
    super(message);
    this.name = "ExtractionError";
  }
}

export interface ElementPort {
  readonly textContent: string | null;
  getAttribute(name: string): string | null;
  querySelector(selector: string): ElementPort | null;
  querySelectorAll(selector: string): ArrayLike<ElementPort>;
}

export interface PagePort extends ElementPort {
  readonly title: string;
  readonly bodyText: string;
}

export interface ListingSummaryRecord {
  listing_id: string;
  listing_url: string;
  title: string;
  price_text: string | null;
  location_date_text: string | null;
  preview_image_url: string | null;
}

export interface SearchPageExtraction {
  kind: "search";
  parser_contract_version: typeof OLX_PARSER_CONTRACT_VERSION;
  source_search_id: string;
  page_url: string;
  observed_at: string;
  listings: ListingSummaryRecord[];
  rejected_card_count: number;
  private_active: true;
  business_active: false;
  all_active: false;
  next_page_url: string | null;
}

export interface ListingDetailRecord {
  kind: "detail";
  parser_contract_version: typeof OLX_PARSER_CONTRACT_VERSION;
  listing_id: string;
  listing_url: string;
  observed_at: string;
  title: string;
  price_text: string | null;
  description: string | null;
  published_at_text: string | null;
  photo_urls: string[];
  seller_display_name: string | null;
  seller_account_type: "private" | "unknown" | "business";
}

export type PageExtraction = SearchPageExtraction | ListingDetailRecord;

const SELECTORS = {
  search: {
    card: '[data-testid="l-card"]',
    listingCount: '[data-testid="listing-count-msg"]',
    link: 'a[href*="/d/obyavlenie/"]',
    title: '[data-testid="ad-card-title"]',
    price: '[data-testid="ad-price"]',
    locationDate: '[data-testid="location-date"]',
    image: "img",
  },
  detail: {
    title: '[data-testid="offer_title"]',
    price: '[data-testid="ad-price-container"]',
    description: '[data-testid="ad_description"]',
    publishedAt: '[data-testid="ad-posted-at"]',
    photo: '[data-testid="ad-photo"] img',
  },
} as const;

const MAX_INVALID_CARD_RATIO = 0.2;

export function extractCurrentPage(
  page: PagePort,
  pageUrl: string,
  observedAt: string,
  sourceSearchId?: string,
): PageExtraction {
  const url = validateOlxUrl(pageUrl);
  detectBlockingPage(page, url);
  if (isListingPath(url.pathname)) {
    return extractListingDetail(page, url, observedAt);
  }
  if (sourceSearchId === undefined || sourceSearchId.trim() === "") {
    throw new ExtractionError(
      "selector_contract_changed",
      "A source search ID is required for an OLX search page",
    );
  }
  return extractSearchPage(page, url, observedAt, sourceSearchId.trim());
}

export function extractSearchPage(
  page: PagePort,
  pageUrl: URL,
  observedAt: string,
  sourceSearchId: string,
): SearchPageExtraction {
  verifyPrivateScope(page, pageUrl);
  const cards = Array.from(page.querySelectorAll(SELECTORS.search.card));
  if (cards.length === 0) {
    const countText = text(page.querySelector(SELECTORS.search.listingCount));
    const countDigits = countText?.match(/\d[\d\s.,]*/u)?.[0].replace(/\D/gu, "");
    if (countDigits !== undefined && /^0+$/u.test(countDigits)) {
      return searchResult(page, pageUrl, observedAt, sourceSearchId, [], 0);
    }
    throw new ExtractionError(
      "selector_contract_changed",
      "OLX search page contains no recognized listing cards",
    );
  }

  const listings: ListingSummaryRecord[] = [];
  let rejectedCardCount = 0;
  const seenIds = new Set<string>();
  for (const card of cards) {
    try {
      const listing = extractSearchCard(card, pageUrl);
      if (!seenIds.has(listing.listing_id)) {
        seenIds.add(listing.listing_id);
        listings.push(listing);
      }
    } catch (error) {
      if (!(error instanceof ExtractionError)) {
        throw error;
      }
      rejectedCardCount += 1;
    }
  }

  if (
    listings.length === 0 ||
    rejectedCardCount / cards.length > MAX_INVALID_CARD_RATIO
  ) {
    throw new ExtractionError(
      "selector_contract_changed",
      `OLX search card contract failed for ${rejectedCardCount} of ${cards.length} cards`,
    );
  }
  return searchResult(page, pageUrl, observedAt, sourceSearchId, listings, rejectedCardCount);
}

export function extractListingDetail(
  page: PagePort,
  pageUrl: URL,
  observedAt: string,
): ListingDetailRecord {
  const listingId = extractListingId(pageUrl);
  const title = requiredText(page.querySelector(SELECTORS.detail.title), "listing title");
  const sourceType = Array.from(page.querySelectorAll('[data-testid="ad-parameters-container"] p'))
    .map(element => normalizedLabel(text(element)));
  const sellerAccountType = sourceType.includes("бизнес") ? "business"
    : sourceType.some(label => label === "частное лицо" || label === "жеке адам") ? "private" : "unknown";
  const displayName = text(page.querySelector('[data-testid="user-profile-user-name"]'));
  if (displayName !== null && (displayName.length > 128 || /[\u0000-\u001f]/u.test(displayName))) {
    throw new ExtractionError("selector_contract_changed", "Invalid source seller display name");
  }
  const photoUrls = uniqueUrls(
    Array.from(page.querySelectorAll(SELECTORS.detail.photo))
      .map((image) => image.getAttribute("src") ?? image.getAttribute("data-src"))
      .map((value) => optionalImageUrl(value, pageUrl))
      .filter((value): value is string => value !== null),
  );
  return {
    kind: "detail",
    parser_contract_version: OLX_PARSER_CONTRACT_VERSION,
    listing_id: listingId,
    listing_url: canonicalListingUrl(pageUrl),
    observed_at: validTimestamp(observedAt),
    title,
    price_text: text(page.querySelector(SELECTORS.detail.price)),
    description: descriptionText(page.querySelector(SELECTORS.detail.description)),
    published_at_text: text(page.querySelector(SELECTORS.detail.publishedAt)),
    photo_urls: photoUrls,
    seller_display_name: displayName,
    seller_account_type: sellerAccountType,
  };
}

function extractSearchCard(card: ElementPort, pageUrl: URL): ListingSummaryRecord {
  const link = card.querySelector(SELECTORS.search.link)
    ?? card.querySelector('a[href*="/d/kk/obyavlenie/"]');
  const href = link?.getAttribute("href");
  if (href === null || href === undefined || href.trim() === "") {
    throw new ExtractionError("selector_contract_changed", "OLX card has no listing URL");
  }
  const listingUrl = validateOlxUrl(new URL(href, pageUrl).href);
  const listingId = extractListingId(listingUrl);
  const title = requiredText(card.querySelector(SELECTORS.search.title), "card title");
  const image = card.querySelector(SELECTORS.search.image);
  return {
    listing_id: listingId,
    listing_url: canonicalListingUrl(listingUrl),
    title,
    price_text: text(card.querySelector(SELECTORS.search.price)),
    location_date_text: text(card.querySelector(SELECTORS.search.locationDate)),
    preview_image_url: optionalImageUrl(
      image?.getAttribute("src") ?? image?.getAttribute("data-src") ?? null,
      pageUrl,
    ),
  };
}

function searchResult(
  page: PagePort,
  pageUrl: URL,
  observedAt: string,
  sourceSearchId: string,
  listings: ListingSummaryRecord[],
  rejectedCardCount: number,
): SearchPageExtraction {
  return {
    kind: "search",
    parser_contract_version: OLX_PARSER_CONTRACT_VERSION,
    source_search_id: sourceSearchId,
    page_url: pageUrl.href,
    observed_at: validTimestamp(observedAt),
    listings,
    rejected_card_count: rejectedCardCount,
    private_active: true,
    business_active: false,
    all_active: false,
    next_page_url: nextPageUrl(page, pageUrl),
  };
}

function nextPageUrl(page: PagePort, pageUrl: URL): string | null {
  const href = page.querySelector('[data-testid="pagination-forward"]')?.getAttribute("href");
  if (!href) return null;
  const next = validateOlxUrl(new URL(href, pageUrl).href);
  const currentQuery = new URLSearchParams(pageUrl.search);
  const nextQuery = new URLSearchParams(next.search);
  const currentPage = Number(currentQuery.get("page") ?? "1");
  const nextPage = Number(nextQuery.get("page"));
  currentQuery.delete("page"); nextQuery.delete("page");
  currentQuery.sort(); nextQuery.sort();
  if (next.origin !== pageUrl.origin || next.pathname !== pageUrl.pathname
      || currentQuery.toString() !== nextQuery.toString() || nextPage !== currentPage + 1) {
    throw new ExtractionError("private_scope_unverified", "Следующая страница OLX изменила параметры поиска");
  }
  return next.href;
}

type ControlSemantic = "private" | "business" | "all";

const CONTROL_ALIASES = new Map<string, ControlSemantic>([
  ["частные", "private"], ["жеке", "private"],
  ["бизнес", "business"],
  ["все объявления", "all"], ["барлық хабарландырулар", "all"],
]);

function normalizedLabel(value: string | null): string {
  return (value ?? "").replace(/\s+/gu, " ").trim().toLowerCase();
}

function controlSemantic(value: string | null): ControlSemantic | "unknown" {
  return CONTROL_ALIASES.get(normalizedLabel(value)) ?? "unknown";
}

function verifyPrivateScope(page: PagePort, pageUrl: URL): void {
  const privateQuery = pageUrl.searchParams.getAll("search[private_business]");
  const controls = { private: [] as ElementPort[], business: [] as ElementPort[], all: [] as ElementPort[] };
  for (const element of Array.from(page.querySelectorAll('button[data-is-active]'))) {
    const semantic = controlSemantic(text(element));
    if (semantic !== "unknown") controls[semantic].push(element);
  }
  const groups = Object.entries(controls);
  // Contradictions are terminal even while other controls are still hydrating.
  if (privateQuery.length !== 1 || privateQuery[0] !== "private"
      || groups.some(([semantic, elements]) => elements.length > 1
        || elements.some(element => element.getAttribute("data-is-active") !== (semantic === "private" ? "true" : "false")))) {
    throw new ExtractionError("private_scope_unverified", "OLX «Частные» не подтверждены — сбор остановлен");
  }
  if (groups.some(([, elements]) => elements.length === 0)) {
    throw new ExtractionError("private_scope_unverified", "OLX «Частные» ещё не подтверждены", true);
  }
}

function validateOlxUrl(value: string): URL {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new ExtractionError("listing_identity_mismatch", "OLX page URL is invalid");
  }
  if (url.protocol !== "https:" || url.hostname !== "www.olx.kz" || url.username || url.password) {
    throw new ExtractionError(
      "listing_identity_mismatch",
      "Page URL is outside the allowed OLX.kz origin",
    );
  }
  // Verified RU/KZ routes share the same listing/search identity. Keep the existing
  // canonical wire URLs so locale redirects cannot change desktop scope or storage keys.
  url.pathname = url.pathname.replace(/^\/kk\//u, "/")
    .replace(/^\/d\/kk\/obyavlenie\//u, "/d/obyavlenie/");
  return url;
}

function extractListingId(url: URL): string {
  const match = /\/d\/obyavlenie\/[^/?#]*-ID([A-Za-z0-9]+)\.html$/u.exec(url.pathname);
  if (match?.[1] === undefined) {
    throw new ExtractionError(
      "listing_identity_mismatch",
      "OLX listing URL does not contain a valid listing ID",
    );
  }
  return match[1];
}

function isListingPath(pathname: string): boolean {
  return pathname.startsWith("/d/obyavlenie/");
}

function detectBlockingPage(page: PagePort, url: URL): void {
  const signal = `${page.title}\n${page.bodyText}`.toLocaleLowerCase("ru");
  if (/captcha|recaptcha|я не робот|проверка безопасности/u.test(signal)) {
    throw new ExtractionError("captcha_required", "OLX requires a browser challenge");
  }
  if (/access denied|доступ ограничен|ошибка 403|ошибка 429/u.test(signal)) {
    throw new ExtractionError("access_denied", "OLX denied access to the page");
  }
  if (url.pathname.startsWith("/account/") || url.pathname.startsWith("/myaccount/")) {
    throw new ExtractionError("login_required", "OLX redirected collection to sign-in");
  }
  if (
    isListingPath(url.pathname) &&
    /объявление удалено|объявление не активно|объявление больше не доступно/u.test(signal)
  ) {
    throw new ExtractionError("listing_removed", "OLX listing is no longer available");
  }
}

function requiredText(element: ElementPort | null, field: string): string {
  const value = text(element);
  if (value === null) {
    throw new ExtractionError("selector_contract_changed", `OLX omitted required ${field}`);
  }
  return value;
}

function text(element: ElementPort | null): string | null {
  const value = element?.textContent?.replace(/\s+/gu, " ").trim();
  return value ? value : null;
}

function descriptionText(element: ElementPort | null): string | null {
  const value = text(element);
  return value?.replace(/^ОПИСАНИЕ\s*/iu, "").trim() || null;
}

function optionalImageUrl(value: string | null, baseUrl: URL): string | null {
  if (value === null || value.trim() === "" || value.startsWith("data:")) {
    return null;
  }
  try {
    const url = new URL(value, baseUrl);
    const allowedHost =
      url.hostname === "apollo.olxcdn.com" || url.hostname.endsWith(".apollo.olxcdn.com");
    return url.protocol === "https:" && allowedHost && url.port === "" ? url.href : null;
  } catch {
    return null;
  }
}

function canonicalListingUrl(url: URL): string {
  return `${url.origin}${url.pathname}`;
}

function uniqueUrls(values: string[]): string[] {
  return [...new Set(values)];
}

function validTimestamp(value: string): string {
  if (!Number.isFinite(Date.parse(value))) {
    throw new ExtractionError("selector_contract_changed", "Observation timestamp is invalid");
  }
  return value;
}
