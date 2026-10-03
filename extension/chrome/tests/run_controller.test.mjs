import assert from "node:assert/strict";
import test from "node:test";
import { BrowserCollectionError } from "../dist/browser_collector.js";
import { CollectorRunController } from "../dist/run_controller.js";

const observedAt = "2026-10-03T09:00:00Z";
const listing = (id) => ({ listing_id: id,
  listing_url: `https://www.olx.kz/d/obyavlenie/laptop-ID${id}.html`,
  title: `Laptop ${id}`, price_text: "120 000 тг.",
  location_date_text: "Алматы, сегодня", preview_image_url: null });
const request = () => ({ type: "run_requested", protocol_version: "2.1",
  request_id: "desktop-request", run_id: "run-one",
  searches: [{ search_id: "gaming", url: "https://www.olx.kz/list/q-rtx/?search%5Bprivate_business%5D=private&search%5Border%5D=created_at%3Adesc" }],
  deadline: "2026-10-03T12:00:00Z", target_processed_count: 2,
  max_detail_attempts: 6, max_search_pages: 3, backfill_start_page: 2,
  navigation_timeout_ms: 30_000, inter_detail_delay_ms: 0 });

class Browser {
  searchCalls = [];
  detailCalls = [];
  listings = [listing("id1"), listing("id2"), listing("id3")];
  pages = null;
  detailError = null;
  searchError = null;
  privateScope = true;
  async collectSearch(search) {
    this.searchCalls.push(search.url);
    if (this.searchError) throw this.searchError;
    const number = Number(new URL(search.url).searchParams.get("page") ?? 1);
    const next = new URL(search.url);
    next.searchParams.set("page", String(number + 1));
    const page = this.pages?.get(number);
    return { kind: "search", parser_contract_version: "olx.kz-2026-10-03.1",
      source_search_id: search.search_id, page_url: search.url, observed_at: observedAt,
      listings: page?.listings ?? this.listings, rejected_card_count: 0,
      private_active: this.privateScope, business_active: false, all_active: false,
      next_page_url: page?.hasNext ? next.href : null };
  }
  async collectDetail(url) {
    this.detailCalls.push(url);
    if (this.detailError) throw this.detailError;
    const id = /-ID([A-Za-z0-9]+)\.html$/u.exec(new URL(url).pathname)[1];
    const source = listing(id);
    return { kind: "detail", parser_contract_version: "olx.kz-2026-10-03.1",
      observed_at: observedAt, listing_id: id, listing_url: url,
      title: source.title, price_text: source.price_text, description: "Clean",
      published_at_text: "Today", photo_urls: [], seller_account_type: "private",
      seller_display_name: "Example Seller" };
  }
  async cancel() {}
}
class Transport {
  sent = [];
  planIds = ["id3", "id1", "id2"];
  onPlan = null;
  summaryIds = new Set();
  candidateIds = null;
  request = request();
  async send(message) { this.sent.push(message); }
  async submitSummary(message) {
    this.sent.push(message);
    const id = message.listing.listing_id;
    if (this.candidateIds === null || this.candidateIds.has(id)) this.summaryIds.add(id);
    return { type: "summary_ack", run_id: message.run_id,
      reply_to: message.request_id, listing_id: id, candidate_count: this.summaryIds.size };
  }
  async requestDetailPlan(message) {
    this.sent.push(message);
    if (this.onPlan) await this.onPlan();
    return { type: "detail_plan", run_id: message.run_id, reply_to: message.request_id,
      listing_ids: this.planIds, target_processed_count: this.planTarget ?? this.request.target_processed_count,
      max_detail_attempts: this.planAttempts ?? this.request.max_detail_attempts };
  }
  async submitDetail(message) {
    this.sent.push(message);
    return { type: "listing_accepted", run_id: message.run_id,
      listing_id: message.listing.listing_id, counts_toward_limit: true };
  }
  async submitSkip(message) {
    this.sent.push(message);
    return { type: "detail_skipped_ack", run_id: message.run_id,
      listing_id: message.listing_id, reply_to: message.request_id };
  }
}
async function execute(browser = new Browser(), transport = new Transport(), changed = {},
  now = () => Date.parse(observedAt), delay = async () => {}) {
  const wanted = { ...request(), ...changed };
  transport.request = wanted;
  const controller = new CollectorRunController(browser, transport, now, delay);
  await controller.start(wanted);
  return controller;
}
const completed = (transport) => {
  const result = transport.sent.at(-1);
  assert.equal(result.type, "run_completed");
  return result;
};

test("verified summaries precede exact ordered plan and target stops before reserve", async () => {
  const browser = new Browser();
  const transport = new Transport();
  await execute(browser, transport);
  assert.deepEqual(browser.detailCalls, [listing("id3").listing_url, listing("id1").listing_url]);
  assert.equal(browser.searchCalls.length, 1);
  assert.deepEqual(transport.sent.map(message => message.type), [
    "run_started", "search_page_verified", "listing_summary", "listing_summary", "listing_summary",
    "search_page_complete", "run_progress", "summary_phase_complete", "detail_attempt_started",
    "listing_detail", "run_progress", "detail_attempt_started", "listing_detail", "run_progress", "run_completed",
  ]);
  const result = completed(transport);
  assert.equal(result.summaries_discovered, 3);
  assert.equal(result.planned_count, 3);
  assert.equal(result.detail_attempt_count, 2);
  assert.equal(result.detail_accepted_count, 2);
  assert.equal(result.processed_count, 2);
  assert.equal(result.target_processed_count, 2);
  assert.equal(result.exhaustion_reason, "target_reached");
});

test("empty plan completes without detail navigation", async () => {
  const browser = new Browser();
  const transport = new Transport();
  transport.planIds = [];
  await execute(browser, transport);
  assert.deepEqual(browser.detailCalls, []);
  assert.equal(completed(transport).planned_count, 0);
  assert.equal(completed(transport).exhaustion_reason, "results_exhausted");
});

for (const changedCount of [0, 4]) {
  test(`ten accepted details preserve ${changedCount} changed results without phantom target`, async () => {
    const browser = new Browser();
    browser.listings = Array.from({ length: 10 }, (_, index) => listing(`id${index}`));
    const transport = new Transport();
    transport.planIds = browser.listings.map(item => item.listing_id);
    let details = 0;
    transport.submitDetail = async message => {
      transport.sent.push(message);
      return { type: "listing_accepted", run_id: message.run_id,
        listing_id: message.listing.listing_id, counts_toward_limit: details++ < changedCount };
    };
    const controller = await execute(browser, transport, { target_processed_count: 10, max_detail_attempts: 22 });
    const result = completed(transport);
    assert.equal(result.detail_accepted_count, 10);
    assert.equal(result.detail_attempt_count, 10);
    assert.equal(result.processed_count, changedCount);
    assert.equal(result.exhaustion_reason, "results_exhausted");
    assert.match(controller.status.detail, new RegExp(`Обработано новых/изменённых: ${changedCount} из 10`));
    const progress = transport.sent.filter(message => message.type === "run_progress" && message.phase === "detail");
    assert.deepEqual(progress.map(message => message.detail_accepted_count), [1,2,3,4,5,6,7,8,9,10]);
  });
}

for (const ids of [["id1", "id1"], ["unknown"], ["id1", "id2", "id3", "id4", "id5", "id6", "id7"]]) {
  test(`invalid ordered plan ${ids.join(",")} opens no detail`, async () => {
    const browser = new Browser();
    const transport = new Transport();
    transport.planIds = ids;
    await execute(browser, transport);
    assert.deepEqual(browser.detailCalls, []);
    assert.equal(transport.sent.at(-1).type, "run_failed");
  });
}

for (const field of ["planTarget", "planAttempts"]) {
  test(`desktop cannot change ${field} after run was requested`, async () => {
    const browser = new Browser();
    const transport = new Transport();
    transport[field] = 1;
    await execute(browser, transport);
    assert.deepEqual(browser.detailCalls, []);
    assert.equal(transport.sent.at(-1).type, "run_failed");
  });
}

test("cancellation while awaiting plan opens no details", async () => {
  const browser = new Browser();
  const transport = new Transport();
  let entered;
  let resolvePlan;
  const planEntered = new Promise(resolve => { entered = resolve; });
  transport.onPlan = () => { entered(); return new Promise(resolve => { resolvePlan = resolve; }); };
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));
  const running = controller.start(request());
  await planEntered;
  await controller.cancel("run-one");
  await running;
  resolvePlan();
  assert.deepEqual(browser.detailCalls, []);
  assert.equal(transport.sent.at(-1).type, "run_cancelled");
});

for (const [code, attempts] of [["listing_removed", 1], ["navigation_timeout", 3]]) {
  test(`${code} advances exact plan through skip and reserve fills target`, async () => {
    const browser = new Browser();
    const original = browser.collectDetail.bind(browser);
    browser.collectDetail = async url => {
      if (url === listing("id1").listing_url) {
        browser.detailCalls.push(url);
        throw new BrowserCollectionError(code, "unavailable");
      }
      return original(url);
    };
    const transport = new Transport();
    const delays = [];
    await execute(browser, transport, {}, undefined, async ms => delays.push(ms));
    assert.deepEqual(browser.detailCalls, [listing("id3").listing_url,
      ...Array(attempts).fill(listing("id1").listing_url), listing("id2").listing_url]);
    const result = completed(transport);
    assert.equal(result.detail_accepted_count, 2);
    assert.equal(result.detail_skipped_count, 1);
    assert.equal(result.detail_attempt_count, attempts + 2);
    assert.equal(result.processed_count, 2);
    assert.equal(result.exhaustion_reason, "target_reached");
    const skip = transport.sent.find(message => message.type === "detail_skipped");
    assert.equal(skip.listing_id, "id1");
    assert.equal(skip.navigation_attempt_count, attempts);
    assert.equal(skip.result_code, code);
    assert.deepEqual(delays, code === "navigation_timeout" ? [5000,10000] : []);
  });
}

test("target fifty is filled by reserve after three removed and two bounded failures", async () => {
  const browser = new Browser();
  browser.listings = Array.from({ length: 60 }, (_, index) => listing(`id${index}`));
  const original = browser.collectDetail.bind(browser);
  browser.collectDetail = async url => {
    const index = Number(/-IDid(\d+)\.html$/u.exec(url)[1]);
    if (index < 5) {
      browser.detailCalls.push(url);
      throw new BrowserCollectionError(index < 3 ? "listing_removed" : "navigation_timeout", "unavailable");
    }
    return original(url);
  };
  const transport = new Transport();
  transport.planIds = browser.listings.map(item => item.listing_id);
  await execute(browser, transport, { target_processed_count: 50, max_detail_attempts: 102 });
  const result = completed(transport);
  assert.equal(result.processed_count, 50);
  assert.equal(result.detail_accepted_count, 50);
  assert.equal(result.detail_skipped_count, 5);
  assert.equal(result.detail_attempt_count, 59);
  assert.equal(result.planned_count, 60);
  assert.equal(result.exhaustion_reason, "target_reached");
  assert.ok(!browser.detailCalls.includes(listing("id55").listing_url));
});

test("actual retry attempts exhaust their independent budget without phantom success", async () => {
  const browser = new Browser();
  const original = browser.collectDetail.bind(browser);
  browser.collectDetail = async url => {
    if (url === listing("id3").listing_url) {
      browser.detailCalls.push(url);
      throw new BrowserCollectionError("navigation_timeout", "retry");
    }
    return original(url);
  };
  const transport = new Transport();
  await execute(browser, transport, { max_detail_attempts: 4 });
  const result = completed(transport);
  assert.equal(browser.detailCalls.length, 4);
  assert.equal(result.detail_attempt_count, 4);
  assert.equal(result.detail_accepted_count, 1);
  assert.equal(result.detail_skipped_count, 1);
  assert.equal(result.processed_count, 1);
  assert.equal(result.exhaustion_reason, "request_budget_exhausted");
});

for (const code of ["captcha_required", "access_denied", "login_required", "private_scope_unverified",
    "protocol_incompatible", "listing_identity_mismatch", "malformed_response", "selector_contract_changed"]) {
  test(`${code} is fatal and cannot be disguised as detail_skipped`, async () => {
    const browser = new Browser();
    browser.detailError = new BrowserCollectionError(code, "fatal");
    const transport = new Transport();
    await execute(browser, transport);
    assert.equal(browser.detailCalls.length, 1);
    assert.equal(transport.sent.at(-1).type, "run_failed");
    assert.equal(transport.sent.at(-1).error_code, code);
    assert.equal(transport.sent.some(message => message.type === "detail_skipped"), false);
  });
}

test("unverified private search sends no summaries or detail plan", async () => {
  const browser = new Browser();
  browser.privateScope = false;
  const transport = new Transport();
  await execute(browser, transport);
  assert.equal(transport.sent.at(-1).error_code, "private_scope_unverified");
  assert.equal(transport.sent.some(message => message.type === "listing_summary"), false);
  assert.deepEqual(browser.detailCalls, []);
});

test("explicit business detail revokes source evidence before fatal completion and never skips", async () => {
  const browser = new Browser();
  const original = browser.collectDetail.bind(browser);
  browser.collectDetail = async url => ({ ...await original(url), seller_account_type: "business" });
  const transport = new Transport();
  await execute(browser, transport);
  assert.equal(transport.sent.at(-1).error_code, "seller_scope_mismatch");
  const mismatch = transport.sent.find(message => message.type === "seller_scope_mismatch");
  assert.equal(mismatch.listing_id, "id3");
  assert.equal(transport.sent.some(message => message.type === "listing_detail" || message.type === "detail_skipped"), false);
});

test("normal delay remains separate from five then ten second retry backoff", async () => {
  const browser = new Browser();
  let failures = 2;
  const original = browser.collectSearch.bind(browser);
  browser.collectSearch = async search => {
    if (failures-- > 0) {
      browser.searchCalls.push(search.url);
      throw new BrowserCollectionError("content_script_unavailable", "not ready");
    }
    return original(search);
  };
  const transport = new Transport();
  const delays = [];
  await execute(browser, transport, { inter_detail_delay_ms: 3000 }, undefined, async ms => delays.push(ms));
  assert.equal(browser.searchCalls.length, 3);
  assert.deepEqual(delays, [5000,10000,3000,3000]);
});

test("page one plus historical overlap keeps scope and deduplicates stable IDs", async () => {
  const browser = new Browser();
  browser.pages = new Map([
    [1, { listings: [listing("id1"),listing("id2")], hasNext: true }],
    [7, { listings: [listing("id2"),listing("id3")], hasNext: true }],
    [8, { listings: [listing("id4")], hasNext: false }],
  ]);
  const transport = new Transport();
  transport.planIds = ["id4", "id1"];
  await execute(browser, transport, { backfill_start_page: 7, max_detail_attempts: 10 });
  assert.deepEqual(browser.searchCalls.map(url => Number(new URL(url).searchParams.get("page") ?? 1)), [1,7,8]);
  for (const url of browser.searchCalls) {
    assert.equal(new URL(url).searchParams.get("search[private_business]"), "private");
    assert.equal(new URL(url).searchParams.get("search[order]"), "created_at:desc");
  }
  const summaries = transport.sent.filter(message => message.type === "listing_summary");
  assert.deepEqual(summaries.map(message => message.listing.listing_id), ["id1","id2","id3","id4"]);
  assert.equal(completed(transport).search_pages_scanned, 3);
  assert.equal(completed(transport).summaries_discovered, 4);
});

test("time budget preserves already accepted work and completes explicitly partial", async () => {
  const browser = new Browser();
  const transport = new Transport();
  let clock = Date.parse(observedAt);
  const original = transport.submitDetail.bind(transport);
  transport.submitDetail = async message => {
    const accepted = await original(message);
    clock = Date.parse(request().deadline);
    return accepted;
  };
  await execute(browser, transport, {}, () => clock);
  const result = completed(transport);
  assert.equal(result.processed_count, 1);
  assert.equal(result.detail_accepted_count, 1);
  assert.equal(result.exhaustion_reason, "time_budget_reached");
  assert.equal(browser.detailCalls.length, 1);
});

test("multiple city searches fail before navigation", async () => {
  const browser = new Browser();
  const transport = new Transport();
  await execute(browser, transport, { searches: [...request().searches, ...request().searches] });
  assert.deepEqual(browser.searchCalls, []);
  assert.equal(transport.sent.at(-1).type, "run_failed");
});
