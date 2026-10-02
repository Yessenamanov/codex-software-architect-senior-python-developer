import assert from "node:assert/strict";
import test from "node:test";
import { BrowserCollectionError } from "../dist/browser_collector.js";
import { CollectorRunController } from "../dist/run_controller.js";

const observedAt = "2026-09-07T09:00:00Z";
const listing = (id) => ({ listing_id: id,
  listing_url: `https://www.olx.kz/d/obyavlenie/laptop-ID${id}.html`,
  title: `Laptop ${id}`, price_text: "120 000 тг.",
  location_date_text: "Алматы, сегодня", preview_image_url: null });
const request = () => ({ type: "run_requested", protocol_version: "2.0",
  request_id: "desktop-request", run_id: "run-one",
  searches: [{ search_id: "gaming", url: "https://www.olx.kz/list/q-rtx/" }],
  deadline: "2026-09-07T12:00:00Z", max_detail_pages: 2,
  navigation_timeout_ms: 30_000, minimum_delay_ms: 0 });

class Browser {
  searchCalls = [];
  detailCalls = [];
  listings = [listing("id1"), listing("id2"), listing("id3")];
  detailError = null;
  searchError = null;
  async collectSearch(search) {
    this.searchCalls.push(search.url);
    if (this.searchError) throw this.searchError;
    return { kind: "search", parser_contract_version: "olx.kz-2026-09-08.1",
      source_search_id: search.search_id, page_url: search.url, observed_at: observedAt,
      listings: this.listings, rejected_card_count: 0 };
  }
  async collectDetail(url) {
    this.detailCalls.push(url);
    if (this.detailError) throw this.detailError;
    const source = this.listings.find((item) => item.listing_url === url);
    return { kind: "detail", parser_contract_version: "olx.kz-2026-09-08.1",
      observed_at: observedAt, listing_id: source.listing_id, listing_url: url,
      title: source.title, price_text: source.price_text, description: "Clean",
      published_at_text: "Today", photo_urls: [] };
  }
  async cancel() {}
}
class Transport {
  sent = [];
  planIds = ["id3", "id1"];
  onPlan = null;
  async send(message) { this.sent.push(message); }
  async submitSummary(message) {
    this.sent.push(message);
    return { type: "summary_ack", run_id: message.run_id,
      reply_to: message.request_id, listing_id: message.listing.listing_id };
  }
  async requestDetailPlan(message) {
    this.sent.push(message);
    if (this.onPlan) await this.onPlan();
    return { type: "detail_plan", run_id: message.run_id, reply_to: message.request_id,
      listing_ids: this.planIds, detail_budget: this.detailBudget ?? 2 };
  }
  async submitDetail(message) {
    this.sent.push(message);
    return { type: "listing_accepted", run_id: message.run_id,
      listing_id: message.listing.listing_id, counts_toward_limit: true };
  }
}

test("summaries precede one ordered plan and only planned details navigate", async () => {
  const browser = new Browser();
  const transport = new Transport();
  await new CollectorRunController(browser, transport, () => Date.parse(observedAt)).start(request());
  assert.deepEqual(browser.detailCalls, [listing("id3").listing_url, listing("id1").listing_url]);
  assert.equal(browser.searchCalls.length, 1);
  assert.deepEqual(transport.sent.map((message) => message.type), [
    "run_started", "listing_summary", "run_progress", "listing_summary", "run_progress",
    "listing_summary", "run_progress",
    "summary_phase_complete", "listing_detail", "run_progress",
    "listing_detail", "run_progress", "run_completed",
  ]);
  assert.equal(transport.sent.at(-1).discovered_count, 3);
  assert.equal(transport.sent.at(-1).planned_count, 2);
  assert.equal(transport.sent.at(-1).detail_count, 2);
  assert.equal(transport.sent.at(-1).processed_count, 2);
  assert.equal(transport.sent.at(-1).detail_budget, 2);
});

test("empty plan completes without detail navigation", async () => {
  const browser = new Browser();
  const transport = new Transport();
  transport.planIds = [];
  await new CollectorRunController(browser, transport, () => Date.parse(observedAt)).start(request());
  assert.deepEqual(browser.detailCalls, []);
  assert.equal(transport.sent.at(-1).planned_count, 0);
  assert.equal(transport.sent.at(-1).exhaustion_reason, "results_exhausted");
});

for (const changedCount of [0, 4]) {
  test(`completion preserves ten read details separately from ${changedCount} changed`, async () => {
    const browser = new Browser();
    browser.listings = Array.from({ length: 10 }, (_, index) => listing(`id${index}`));
    const transport = new Transport();
    transport.planIds = browser.listings.map((item) => item.listing_id);
    transport.detailBudget = 10;
    let details = 0;
    transport.submitDetail = async (message) => ({
      type: "listing_accepted", run_id: message.run_id,
      listing_id: message.listing.listing_id, counts_toward_limit: details++ < changedCount,
    });
    const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));
    await controller.start({ ...request(), max_detail_pages: 10 });
    assert.equal(transport.sent.at(-1).detail_count, 10);
    assert.equal(transport.sent.at(-1).processed_count, changedCount);
    assert.equal(transport.sent.at(-1).exhaustion_reason, "target_reached");
    assert.equal(controller.status.detail,
      `Прочитано карточек: 10 из 10. Новых/изменённых: ${changedCount}. Сбор завершён: цель достигнута`);
    const progress = transport.sent.filter((message) => message.type === "run_progress" && message.phase === "detail");
    assert.deepEqual(progress.map((message) => message.detail_count), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
  });
}

for (const ids of [["id1", "id1"], ["unknown"], ["id1", "id2", "id3"]]) {
  test(`invalid plan ${ids.join(",")} opens no detail`, async () => {
    const browser = new Browser();
    const transport = new Transport();
    transport.planIds = ids;
    await new CollectorRunController(browser, transport, () => Date.parse(observedAt)).start(request());
    assert.deepEqual(browser.detailCalls, []);
    assert.equal(transport.sent.at(-1).type, "run_failed");
  });
}

test("cancellation while awaiting plan opens no details", async () => {
  const browser = new Browser();
  const transport = new Transport();
  let entered;
  let resolvePlan;
  const planEntered = new Promise((resolve) => { entered = resolve; });
  transport.onPlan = () => { entered(); return new Promise((resolve) => { resolvePlan = resolve; }); };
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
  test(`${code} below aggregate budget stops the plan with truthful counters`, async () => {
    const browser = new Browser();
    const original = browser.collectDetail.bind(browser);
    browser.collectDetail = async (url) => {
      if (url === listing("id1").listing_url) {
        browser.detailCalls.push(url);
        throw new BrowserCollectionError(code, "unavailable");
      }
      return original(url);
    };
    const transport = new Transport();
    transport.planIds = ["id3", "id1", "id2"];
    transport.detailBudget = 3;
    const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt), async () => {});
    await controller.start({ ...request(), max_detail_pages: 3 });
    assert.deepEqual(browser.detailCalls, [listing("id3").listing_url,
      ...Array(attempts).fill(listing("id1").listing_url)]);
    const completed = transport.sent.at(-1);
    assert.equal(completed.type, "run_completed");
    assert.equal(completed.discovered_count, 3);
    assert.equal(completed.planned_count, 3);
    assert.equal(completed.detail_count, 1);
    assert.equal(completed.processed_count, 1);
    assert.equal(completed.detail_budget, 3);
    assert.equal(completed.exhaustion_reason, "results_exhausted");
    assert.doesNotMatch(controller.status.detail, /защитный лимит/);
  });
}

test("aggregate navigation budget counts retries and completes with accepted prefix", async () => {
  const browser = new Browser();
  browser.listings = Array.from({ length: 172 }, (_, index) => listing(`id${index}`));
  const original = browser.collectDetail.bind(browser);
  const attempts = new Map();
  browser.collectDetail = async (url) => {
    const attempt = (attempts.get(url) ?? 0) + 1;
    attempts.set(url, attempt);
    if (attempt < 3) {
      browser.detailCalls.push(url);
      throw new BrowserCollectionError("navigation_timeout", "retry");
    }
    return original(url);
  };
  const transport = new Transport();
  transport.planIds = browser.listings.map((item) => item.listing_id);
  transport.detailBudget = 172;
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt), async () => {});
  await controller.start({ ...request(), max_detail_pages: 172 });
  assert.equal(browser.searchCalls.length + browser.detailCalls.length, 512);
  assert.equal(attempts.get(listing("id170").listing_url), 1);
  assert.equal(attempts.has(listing("id171").listing_url), false);
  const completed = transport.sent.at(-1);
  assert.equal(completed.type, "run_completed");
  assert.equal(completed.discovered_count, 172);
  assert.equal(completed.planned_count, 172);
  assert.equal(completed.detail_count, 170);
  assert.equal(completed.processed_count, 170);
  assert.equal(completed.detail_budget, 172);
  assert.equal(completed.exhaustion_reason, "request_budget_exhausted");
  assert.match(controller.status.detail, /защитный лимит/);
});

test("CAPTCHA remains a circuit breaker", async () => {
  const browser = new Browser();
  browser.searchError = new BrowserCollectionError("captcha_required", "challenge");
  const transport = new Transport();
  await new CollectorRunController(browser, transport, () => Date.parse(observedAt)).start(request());
  assert.equal(browser.searchCalls.length, 1);
  assert.equal(transport.sent.at(-1).error_code, "captcha_required");
});

test("navigation retries retain the minimum delay and one search page", async () => {
  const browser = new Browser();
  let failures = 2;
  const original = browser.collectSearch.bind(browser);
  browser.collectSearch = async (search) => {
    if (failures-- > 0) {
      browser.searchCalls.push(search.url);
      throw new BrowserCollectionError("content_script_unavailable", "not ready");
    }
    return original(search);
  };
  const transport = new Transport();
  const delays = [];
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt),
    async (milliseconds) => { delays.push(milliseconds); });
  await controller.start({ ...request(), minimum_delay_ms: 10_000 });
  assert.equal(browser.searchCalls.length, 3);
  assert.ok(browser.searchCalls.every((url) => !new URL(url).searchParams.has("page")));
  assert.deepEqual(delays, [10_000, 10_000, 10_000, 10_000]);
});

test("multiple searches fail before navigation", async () => {
  const browser = new Browser();
  const transport = new Transport();
  await new CollectorRunController(browser, transport, () => Date.parse(observedAt)).start({
    ...request(), searches: [...request().searches, ...request().searches],
  });
  assert.deepEqual(browser.searchCalls, []);
  assert.equal(transport.sent.at(-1).type, "run_failed");
});
