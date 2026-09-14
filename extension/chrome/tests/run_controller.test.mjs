import assert from "node:assert/strict";
import test from "node:test";

import { BrowserCollectionError } from "../dist/browser_collector.js";
import { CollectorRunController } from "../dist/run_controller.js";

const observedAt = "2026-09-07T09:00:00Z";

function listingFor(index) {
  const id = `id${String(index).padStart(4, "0")}`;
  return {
    listing_id: id,
    listing_url: `https://www.olx.kz/d/obyavlenie/laptop-ID${id}.html`,
    title: `Laptop ${index}`,
    price_text: "120 000 тг.",
    location_date_text: "Алматы, сегодня",
    preview_image_url: null,
  };
}

function request(overrides = {}) {
  return {
    type: "run_requested",
    protocol_version: "1.0",
    request_id: "desktop-request",
    run_id: "run-one",
    searches: [{ search_id: "gaming", url: "https://www.olx.kz/list/q-rtx/" }],
    deadline: "2026-09-07T12:00:00Z",
    max_detail_pages: 25,
    navigation_timeout_ms: 30_000,
    minimum_delay_ms: 0,
    ...overrides,
  };
}

function searchPage(searchId, page, listings) {
  const pageUrl = new URL("https://www.olx.kz/list/q-rtx/");
  if (page > 1) {
    pageUrl.searchParams.set("page", String(page));
  }
  return {
    kind: "search",
    parser_contract_version: "olx.kz-2026-09-08.1",
    source_search_id: searchId,
    page_url: pageUrl.href,
    observed_at: observedAt,
    listings,
    rejected_card_count: 0,
  };
}

function detailPage(summary) {
  return {
    kind: "detail",
    parser_contract_version: "olx.kz-2026-09-08.1",
    listing_id: summary.listing_id,
    listing_url: summary.listing_url,
    observed_at: observedAt,
    title: summary.title,
    price_text: summary.price_text,
    description: "Clean laptop",
    published_at_text: "Сегодня",
    photo_urls: [],
  };
}

class FakeBrowser {
  searchCalls = [];
  detailCalls = [];
  cancelCalls = 0;
  pages = new Map();
  searchError = null;

  async collectSearch(search) {
    this.searchCalls.push(search.url);
    if (this.searchError !== null) {
      throw this.searchError;
    }
    const url = new URL(search.url);
    const page = Number.parseInt(url.searchParams.get("page") ?? "1", 10);
    return this.pages.get(`${search.search_id}:${page}`) ?? searchPage(search.search_id, page, []);
  }

  async collectDetail(url) {
    this.detailCalls.push(url);
    const id = /-ID([A-Za-z0-9]+)\.html$/u.exec(new URL(url).pathname)?.[1];
    if (id === undefined) {
      throw new Error("invalid detail URL");
    }
    const summary = [...this.pages.values()]
      .flatMap((page) => page.listings)
      .find((candidate) => candidate.listing_id === id);
    if (summary === undefined) {
      throw new Error("detail listing not found");
    }
    return detailPage(summary);
  }

  async cancel() {
    this.cancelCalls += 1;
  }
}

class FakeTransport {
  sent = [];
  needsDetail = () => true;
  countsTowardLimit = () => true;

  async send(message) {
    this.sent.push(message);
  }

  async submitSummary(message) {
    this.sent.push(message);
    return {
      type: "listing_disposition",
      protocol_version: "1.0",
      request_id: `desktop-summary-${message.request_id}`,
      run_id: message.run_id,
      reply_to: message.request_id,
      listing_id: message.listing.listing_id,
      needs_detail: this.needsDetail(message.listing),
    };
  }

  async submitDetail(message) {
    this.sent.push(message);
    return {
      type: "listing_accepted",
      protocol_version: "1.0",
      request_id: `desktop-detail-${message.request_id}`,
      run_id: message.run_id,
      reply_to: message.request_id,
      listing_id: message.listing.listing_id,
      is_new_listing: true,
      created_snapshot: true,
      price_changed: false,
      counts_toward_limit: this.countsTowardLimit(message.listing),
    };
  }
}

function addSequentialPages(browser, searchId, total, pageSize = 25, start = 1) {
  for (let offset = 0, page = 1; offset < total; offset += pageSize, page += 1) {
    const listings = Array.from(
      { length: Math.min(pageSize, total - offset) },
      (_, index) => listingFor(start + offset + index),
    );
    browser.pages.set(`${searchId}:${page}`, searchPage(searchId, page, listings));
  }
}

for (const target of [1, 2, 5, 20, 40, 200]) {
  test(`generic listing target N=${target} counts only accepted unique details`, async () => {
    const browser = new FakeBrowser();
    addSequentialPages(browser, "gaming", 320);
    const transport = new FakeTransport();
    transport.needsDetail = (listing) => Number.parseInt(listing.listing_id.slice(2), 10) % 5 !== 0;
    transport.countsTowardLimit = (listing) =>
      Number.parseInt(listing.listing_id.slice(2), 10) % 7 !== 0;
    const controller = new CollectorRunController(
      browser,
      transport,
      () => Date.parse(observedAt),
    );

    await controller.start(request({ max_detail_pages: target }));

    const completed = transport.sent.at(-1);
    assert.equal(completed.type, "run_completed");
    assert.equal(completed.target_count, target);
    assert.equal(completed.processed_count, target);
    assert.equal(completed.exhaustion_reason, "target_reached");
    assert.ok(browser.detailCalls.length >= target);
  });
}

test("pagination reports explicit exhaustion before N", async () => {
  const browser = new FakeBrowser();
  addSequentialPages(browser, "gaming", 27, 10);
  const transport = new FakeTransport();
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(request({ max_detail_pages: 40 }));

  const completed = transport.sent.at(-1);
  assert.equal(completed.type, "run_completed");
  assert.equal(completed.target_count, 40);
  assert.equal(completed.processed_count, 27);
  assert.equal(completed.exhaustion_reason, "results_exhausted");
  assert.match(controller.status.detail, /Запрошено: 40\. Проверено: 27/u);
  assert.ok(browser.searchCalls.some((url) => new URL(url).searchParams.get("page") === "4"));
});

test("cross-page and cross-city duplicates never reduce the target", async () => {
  const browser = new FakeBrowser();
  const firstPage = Array.from({ length: 5 }, (_, index) => listingFor(index + 1));
  const secondPage = [listingFor(5), listingFor(6), listingFor(7), listingFor(8)];
  browser.pages.set("almaty:1", searchPage("almaty", 1, firstPage));
  browser.pages.set("almaty:2", searchPage("almaty", 2, secondPage));
  browser.pages.set("astana:1", searchPage("astana", 1, [listingFor(1), listingFor(9), listingFor(10)]));
  const transport = new FakeTransport();
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(
    request({
      max_detail_pages: 8,
      searches: [
        { search_id: "almaty", url: "https://www.olx.kz/almaty/list/" },
        { search_id: "astana", url: "https://www.olx.kz/astana/list/" },
      ],
    }),
  );

  const completed = transport.sent.at(-1);
  assert.equal(completed.processed_count, 8);
  assert.equal(completed.exhaustion_reason, "target_reached");
  assert.equal(new Set(browser.detailCalls).size, browser.detailCalls.length);
});

test("repeated result set stops pagination without an infinite loop", async () => {
  const browser = new FakeBrowser();
  const repeated = Array.from({ length: 3 }, (_, index) => listingFor(index + 1));
  browser.pages.set("gaming:1", searchPage("gaming", 1, repeated));
  browser.pages.set("gaming:2", searchPage("gaming", 2, repeated));
  const transport = new FakeTransport();
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(request({ max_detail_pages: 5 }));

  const completed = transport.sent.at(-1);
  assert.equal(completed.processed_count, 3);
  assert.equal(completed.exhaustion_reason, "results_exhausted");
  assert.equal(browser.searchCalls.length, 2);
});

test("early rejected and non-counting details are replaced by later candidates", async () => {
  const browser = new FakeBrowser();
  addSequentialPages(browser, "gaming", 10, 4);
  const transport = new FakeTransport();
  transport.needsDetail = (candidate) => candidate.listing_id !== "id0001";
  transport.countsTowardLimit = (candidate) => candidate.listing_id !== "id0002";
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(request({ max_detail_pages: 5 }));

  const completed = transport.sent.at(-1);
  assert.equal(completed.processed_count, 5);
  assert.ok(completed.discovered_count >= 7);
  assert.ok(browser.detailCalls.length >= 6);
});

test("run controller cancels immediately while waiting between pages", async () => {
  const browser = new FakeBrowser();
  addSequentialPages(browser, "gaming", 5);
  const transport = new FakeTransport();
  const controller = new CollectorRunController(
    browser,
    transport,
    () => Date.parse(observedAt),
    () => new Promise(() => undefined),
  );

  const running = controller.start(request({ minimum_delay_ms: 300_000 }));
  while (!transport.sent.some((message) => message.type === "run_progress")) {
    await new Promise((resolve) => setImmediate(resolve));
  }
  await controller.cancel("run-one");
  await running;

  assert.equal(controller.status.phase, "cancelled");
  assert.equal(transport.sent.at(-1).type, "run_cancelled");
});

test("retryable Chrome failures use bounded backoff", async () => {
  const browser = new FakeBrowser();
  addSequentialPages(browser, "gaming", 1);
  let failures = 2;
  const original = browser.collectSearch.bind(browser);
  browser.collectSearch = async (search) => {
    if (failures > 0) {
      failures -= 1;
      browser.searchCalls.push(search.url);
      throw new BrowserCollectionError("content_script_unavailable", "not ready");
    }
    return original(search);
  };
  const delays = [];
  const controller = new CollectorRunController(
    browser,
    new FakeTransport(),
    () => Date.parse(observedAt),
    async (milliseconds) => delays.push(milliseconds),
  );

  await controller.start(request({ max_detail_pages: 1 }));

  assert.equal(browser.searchCalls.length, 3);
  assert.deepEqual(delays, [1_000, 2_000]);
  assert.equal(controller.status.phase, "completed");
});

test("CAPTCHA is an unrecoverable circuit-breaker failure", async () => {
  const browser = new FakeBrowser();
  browser.searchError = new BrowserCollectionError("captcha_required", "challenge");
  const transport = new FakeTransport();
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(request());

  assert.equal(browser.searchCalls.length, 1);
  assert.equal(transport.sent.at(-1).type, "run_failed");
  assert.equal(transport.sent.at(-1).error_code, "captcha_required");
  assert.equal(controller.status.phase, "failed");
});
