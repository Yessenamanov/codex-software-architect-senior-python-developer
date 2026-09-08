import assert from "node:assert/strict";
import test from "node:test";

import { BrowserCollectionError } from "../dist/browser_collector.js";
import { CollectorRunController } from "../dist/run_controller.js";

const observedAt = "2026-09-07T09:00:00Z";
const listing = {
  listing_id: "abc123",
  listing_url: "https://www.olx.kz/d/obyavlenie/laptop-IDabc123.html",
  title: "Laptop",
  price_text: "120 000 тг.",
  location_date_text: "Алматы, сегодня",
  preview_image_url: null,
};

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

function searchPage(listings = [listing]) {
  return {
    kind: "search",
    parser_contract_version: "olx.kz-2026-09-08.1",
    source_search_id: "gaming",
    page_url: "https://www.olx.kz/list/q-rtx/",
    observed_at: observedAt,
    listings,
    rejected_card_count: 0,
  };
}

function detailPage() {
  return {
    kind: "detail",
    parser_contract_version: "olx.kz-2026-09-08.1",
    listing_id: listing.listing_id,
    listing_url: listing.listing_url,
    observed_at: observedAt,
    title: listing.title,
    price_text: listing.price_text,
    description: "Clean laptop",
    published_at_text: "Сегодня",
    photo_urls: [],
  };
}

class FakeBrowser {
  searchCalls = 0;
  detailCalls = 0;
  cancelCalls = 0;
  searchResult = searchPage();
  detailResult = detailPage();
  searchError = null;

  async collectSearch() {
    this.searchCalls += 1;
    if (this.searchError !== null) {
      throw this.searchError;
    }
    return this.searchResult;
  }

  async collectDetail() {
    this.detailCalls += 1;
    return this.detailResult;
  }

  async cancel() {
    this.cancelCalls += 1;
  }
}

class FakeTransport {
  sent = [];
  needsDetail = true;

  async send(message) {
    this.sent.push(message);
  }

  async submitSummary(message) {
    this.sent.push(message);
    return {
      type: "listing_disposition",
      protocol_version: "1.0",
      request_id: "desktop-summary-reply",
      run_id: message.run_id,
      reply_to: message.request_id,
      listing_id: message.listing.listing_id,
      needs_detail: this.needsDetail,
    };
  }

  async submitDetail(message) {
    this.sent.push(message);
    return {
      type: "listing_accepted",
      protocol_version: "1.0",
      request_id: "desktop-detail-reply",
      run_id: message.run_id,
      reply_to: message.request_id,
      listing_id: message.listing.listing_id,
      is_new_listing: true,
      created_snapshot: true,
      price_changed: false,
    };
  }
}

test("run controller performs the summary handshake before collecting detail", async () => {
  const browser = new FakeBrowser();
  const transport = new FakeTransport();
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(request());

  assert.equal(browser.searchCalls, 1);
  assert.equal(browser.detailCalls, 1);
  assert.deepEqual(
    transport.sent.map((message) => message.type),
    [
      "run_started",
      "listing_summary",
      "run_progress",
      "listing_detail",
      "run_progress",
      "run_completed",
    ],
  );
  assert.equal(controller.status.phase, "completed");
});

test("run controller skips detail when desktop reports an unchanged listing", async () => {
  const browser = new FakeBrowser();
  const transport = new FakeTransport();
  transport.needsDetail = false;
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(request());

  assert.equal(browser.detailCalls, 0);
  assert.equal(transport.sent.at(-1).detail_count, 0);
});

test("run controller enforces the requested detail-page limit", async () => {
  const browser = new FakeBrowser();
  browser.searchResult = searchPage([
    listing,
    {
      ...listing,
      listing_id: "def456",
      listing_url: "https://www.olx.kz/d/obyavlenie/laptop-IDdef456.html",
    },
    {
      ...listing,
      listing_id: "ghi789",
      listing_url: "https://www.olx.kz/d/obyavlenie/laptop-IDghi789.html",
    },
  ]);
  const transport = new FakeTransport();
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(request({ max_detail_pages: 1 }));

  assert.equal(browser.searchCalls, 1);
  assert.equal(browser.detailCalls, 1);
  assert.equal(transport.sent.filter((message) => message.type === "listing_summary").length, 3);
  assert.equal(transport.sent.at(-1).discovered_count, 3);
  assert.equal(transport.sent.at(-1).detail_count, 1);
});

test("run controller cancels immediately while waiting between pages", async () => {
  const browser = new FakeBrowser();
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

  assert.equal(browser.detailCalls, 0);
  assert.equal(controller.status.phase, "cancelled");
  assert.equal(transport.sent.at(-1).type, "run_cancelled");
});

test("run controller retries navigation timeout with bounded backoff", async () => {
  const browser = new FakeBrowser();
  let failures = 2;
  browser.collectSearch = async () => {
    browser.searchCalls += 1;
    if (failures > 0) {
      failures -= 1;
      throw new BrowserCollectionError("navigation_timeout", "slow page");
    }
    return browser.searchResult;
  };
  const delays = [];
  const controller = new CollectorRunController(
    browser,
    new FakeTransport(),
    () => Date.parse(observedAt),
    async (milliseconds) => delays.push(milliseconds),
  );

  await controller.start(request());

  assert.equal(browser.searchCalls, 3);
  assert.deepEqual(delays, [1_000, 2_000]);
  assert.equal(controller.status.phase, "completed");
});

test("run controller counts timeout retries against the aggregate navigation budget", async () => {
  const browser = new FakeBrowser();
  browser.searchResult = searchPage([
    listing,
    {
      ...listing,
      listing_id: "def456",
      listing_url: "https://www.olx.kz/d/obyavlenie/laptop-IDdef456.html",
    },
  ]);
  browser.collectDetail = async () => {
    browser.detailCalls += 1;
    throw new BrowserCollectionError("navigation_timeout", "slow detail page");
  };
  const transport = new FakeTransport();
  const delays = [];
  const controller = new CollectorRunController(
    browser,
    transport,
    () => Date.parse(observedAt),
    async (milliseconds) => delays.push(milliseconds),
  );

  await controller.start(request({ max_detail_pages: 2 }));

  assert.equal(browser.searchCalls, 1);
  assert.equal(browser.detailCalls, 2);
  assert.deepEqual(delays, [1_000]);
  assert.equal(transport.sent.at(-1).type, "run_completed");
  assert.equal(transport.sent.at(-1).detail_count, 0);
  assert.equal(controller.status.phase, "completed");
});

test("run controller circuit breaker stops immediately on CAPTCHA", async () => {
  const browser = new FakeBrowser();
  browser.searchError = new BrowserCollectionError("captcha_required", "challenge");
  const transport = new FakeTransport();
  const controller = new CollectorRunController(browser, transport, () => Date.parse(observedAt));

  await controller.start(request());

  assert.equal(browser.searchCalls, 1);
  assert.equal(transport.sent.at(-1).type, "run_failed");
  assert.equal(transport.sent.at(-1).error_code, "captcha_required");
  assert.equal(controller.status.phase, "failed");
});
