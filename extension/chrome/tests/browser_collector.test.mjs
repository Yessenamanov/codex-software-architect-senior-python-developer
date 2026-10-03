import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { ChromeTabCollector } from "../dist/browser_collector.js";
import { CollectorRunController } from "../dist/run_controller.js";

const locales = JSON.parse(await readFile(
  new URL("fixtures/olx_locale_variants.json", import.meta.url), "utf8"));

class FixtureElement {
  constructor(node) { this.node = node; }
  get textContent() { return this.node.text ?? null; }
  getAttribute(name) { return this.node.attributes?.[name] ?? null; }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  querySelectorAll(selector) {
    return (this.node.selectors?.[selector] ?? []).map((node) => new FixtureElement(node));
  }
}

function event() {
  const listeners = new Set();
  return {
    addListener: (listener) => listeners.add(listener),
    removeListener: (listener) => listeners.delete(listener),
    emit: (...args) => { for (const listener of [...listeners]) listener(...args); },
    get size() { return listeners.size; },
  };
}

async function installChrome(t, options = {}) {
  const contentScript = await readFile(new URL("../dist/content_script.js", import.meta.url), "utf8");
  const pages = await Promise.all(["olx_search_page.json", "olx_detail_page.json"].map(async (name) =>
    JSON.parse(await readFile(new URL(`fixtures/${name}`, import.meta.url), "utf8")).page));
  if (options.locale === "kk") {
    pages[0].url = pages[0].url.replace("www.olx.kz/", "www.olx.kz/kk/");
    pages[0].selectors['button[data-is-active]'] = structuredClone(locales.kk.controls);
    for (const card of pages[0].selectors['[data-testid="l-card"]']) {
      const selector = 'a[href*="/d/obyavlenie/"]';
      const links = card.selectors[selector];
      delete card.selectors[selector];
      card.selectors['a[href*="/d/kk/obyavlenie/"]'] = links;
      for (const link of links) link.attributes.href = link.attributes.href.replace("/d/obyavlenie/", "/d/kk/obyavlenie/");
    }
    pages[1].url = pages[1].url.replace("/d/obyavlenie/", "/d/kk/obyavlenie/");
    pages[1].selectors['[data-testid="ad-parameters-container"] p'] = [{ text: locales.kk.private_detail }];
  }
  const calls = { created: [], removed: [], messages: [], maxOpen: 0 };
  const open = new Map();
  const onUpdated = event();
  const onRemoved = event();
  const forbidden = () => { assert.fail("Collector must not activate tabs or focus/create windows"); };
  let nextId = 100;
  const api = {
    tabs: {
      onUpdated, onRemoved,
      update: forbidden, highlight: forbidden,
      async get(id) {
        if (!open.has(id)) throw new Error("No tab with id");
        return { id, status: options.loading && !options.completedBeforeListener ? "loading" : "complete" };
      },
      async create(properties) {
        calls.created.push(properties);
        assert.equal(properties.active, false, "Managed search and detail tabs must remain inactive");
        const page = pages.find((page) => page.url === properties.url);
        assert.ok(page, "Only an existing sanitized fixture may be navigated");
        const document = new FixtureElement(page);
        document.title = page.title;
        document.body = { innerText: page.body_text };
        document.documentElement = document;
        document.visibilityState = "hidden";
        document.hidden = true;
        document.hasFocus = () => false;
        if (options.prepareDocument) options.prepareDocument(document, page);
        let listener;
        runInNewContext(contentScript, {
          chrome: { runtime: { onMessage: { addListener: (handler) => { listener = handler; } } } },
          document, window: { location: { href: page.url } }, URL,
        });
        const id = nextId++;
        open.set(id, listener);
        calls.maxOpen = Math.max(calls.maxOpen, open.size);
        return { id, status: options.loading ? "loading" : "complete", active: false };
      },
      async sendMessage(id, message) {
        calls.messages.push({ id, message });
        if (options.onMessage) await options.onMessage(id, message);
        const listener = open.get(id);
        if (!listener) throw new Error("No tab with id");
        let response;
        listener(message, {}, (value) => { response = value; });
        assert.notEqual(response, undefined);
        return response;
      },
      async remove(id) {
        calls.removed.push(id);
        if (open.delete(id)) onRemoved.emit(id);
      },
    },
    windows: new Proxy({}, { get: () => forbidden }),
  };
  const previous = globalThis.chrome;
  globalThis.chrome = api;
  t.after(() => { globalThis.chrome = previous; });
  return { api, calls, pages, open };
}

for (const kind of ["search", "detail"]) {
  test(`${kind} background tab executes bundled hidden-document readiness/extraction and closes`, async (t) => {
    const { calls, pages, open } = await installChrome(t);
    const collector = new ChromeTabCollector();
    const result = kind === "search"
      ? await collector.collectSearch({ search_id: "fixture-search", url: pages[0].url }, 1000)
      : await collector.collectDetail(pages[1].url, 1000);
    assert.equal(result.kind, kind);
    if (kind === "search") {
      assert.equal(result.source_search_id, "fixture-search");
      assert.equal(result.listings.length, 2);
      assert.equal(result.listings[0].title, "Example Notebook One");
    } else {
      assert.equal(result.listing_id, "fixture1");
      assert.equal(result.description, "Intel Core i5, 16 GB RAM, 512 GB SSD.");
      assert.equal(result.photo_urls.length, 2);
    }
    assert.equal(calls.created.length, 1);
    assert.deepEqual(calls.messages.map(({ message }) => message.command),
      ["collector_ready", "extract_current_page"]);
    assert.deepEqual(calls.removed, [100]);
    assert.equal(open.size, 0);
  });
}

for (const kind of ["search", "detail"]) {
  test(`KZ ${kind} URLs and labels cross the bundled content-script boundary as canonical wire records`, async (t) => {
    const { calls, pages, open } = await installChrome(t, { locale: "kk" });
    const collector = new ChromeTabCollector();
    const result = kind === "search"
      ? await collector.collectSearch({ search_id: "kk", url: pages[0].url }, 1000)
      : await collector.collectDetail(pages[1].url, 1000);
    assert.equal(result.kind, kind);
    if (kind === "search") {
      assert.equal(result.private_active, true);
      assert.equal(result.page_url, pages[0].url.replace("www.olx.kz/kk/", "www.olx.kz/"));
      assert.equal(result.listings.length, 2);
      assert.ok(result.listings.every(listing => listing.listing_url.includes("/d/obyavlenie/")));
    } else {
      assert.equal(result.seller_account_type, "private");
      assert.equal(result.listing_id, "fixture1");
      assert.equal(result.listing_url, pages[1].url.replace("/d/kk/obyavlenie/", "/d/obyavlenie/"));
    }
    assert.equal(calls.created.length, 1);
    assert.equal(calls.created[0].active, false);
    assert.deepEqual(calls.removed, [100]);
    assert.equal(open.size, 0);
  });
}

for (const countText of [null, "Мы нашли 0 объявлений", "Мы нашли 92 объявления"]) {
  test(`hidden initial shell (${countText}) waits for hydrated summaries`, async (t) => {
    let document;
    let hydrated;
    let extractions = 0;
    const { calls, pages, open } = await installChrome(t, {
      prepareDocument: (current, page) => {
        if (page !== undefined && page.url.includes("/list/")) {
          document = current;
          hydrated = current.node;
          current.node = { ...page, selectors: countText === null ? {
            'button[data-is-active]': page.selectors['button[data-is-active]'],
          } : {
            'button[data-is-active]': page.selectors['button[data-is-active]'],
            '[data-testid="listing-count-msg"]': [{ text: countText }],
          } };
        }
      },
      onMessage: async (_id, message) => {
        if (message.command === "extract_current_page" && ++extractions === 3) {
          document.node = hydrated;
        }
      },
    });
    const result = await new ChromeTabCollector().collectSearch(
      { search_id: "hydration", url: pages[0].url }, 1000);
    assert.equal(result.listings.length, 2);
    assert.equal(extractions, 3);
    assert.equal(calls.created.length, 1);
    assert.equal(calls.maxOpen, 1);
    assert.deepEqual(calls.removed, [100]);
    assert.equal(open.size, 0);
  });
}

test("stable explicit zero is accepted only after the bounded DOM wait", async (t) => {
  const { calls, pages } = await installChrome(t, {
    prepareDocument: (document, page) => {
      document.node = { ...page, selectors: {
        'button[data-is-active]': page.selectors['button[data-is-active]'],
        '[data-testid="listing-count-msg"]': [{ text: "Мы нашли 0 объявлений" }],
      } };
    },
  });
  const result = await new ChromeTabCollector().collectSearch(
    { search_id: "empty", url: pages[0].url }, 350);
  assert.equal(result.listings.length, 0);
  assert.ok(calls.messages.filter(({ message }) => message.command === "extract_current_page").length > 1);
  assert.equal(calls.created.length, 1);
  assert.deepEqual(calls.removed, [100]);
});

test("positive result count without hydrated cards never becomes a successful zero", async (t) => {
  const { pages, calls } = await installChrome(t, {
    prepareDocument: (document, page) => {
      document.node = { ...page, selectors: {
        'button[data-is-active]': page.selectors['button[data-is-active]'],
        '[data-testid="listing-count-msg"]': [{ text: "We found more than 1,000 listings" }],
      } };
    },
  });
  await assert.rejects(new ChromeTabCollector().collectSearch(
    { search_id: "missing", url: pages[0].url }, 350),
    (error) => error.code === "selector_contract_changed");
  assert.deepEqual(calls.removed, [100]);
});

test("background navigation completion precedes readiness retries without extra navigation", async (t) => {
  let readyAttempts = 0;
  const { api, calls, pages } = await installChrome(t, {
    loading: true,
    onMessage: async (_id, message) => {
      if (message.command === "collector_ready" && ++readyAttempts === 1) {
        throw new Error("Receiving end does not exist");
      }
    },
  });
  const pending = new ChromeTabCollector().collectSearch({ search_id: "search", url: pages[0].url }, 1000);
  await new Promise(setImmediate);
  assert.deepEqual(calls.messages, []);
  api.tabs.onUpdated.emit(999, { status: "complete" });
  assert.deepEqual(calls.messages, []);
  api.tabs.onUpdated.emit(100, { status: "complete" });
  assert.equal((await pending).kind, "search");
  assert.equal(calls.created.length, 1);
  assert.deepEqual(calls.messages.map(({ message }) => message.command),
    ["collector_ready", "collector_ready", "extract_current_page"]);
  assert.deepEqual(calls.removed, [100]);
  assert.equal(api.tabs.onUpdated.size, 0);
  assert.equal(api.tabs.onRemoved.size, 0);
});

test("cancellation closes the background tab and clears navigation listeners", async (t) => {
  const { api, calls, pages, open } = await installChrome(t, { loading: true });
  const collector = new ChromeTabCollector();
  const pending = collector.collectDetail(pages[1].url, 1000);
  const rejected = assert.rejects(pending, (error) => error.code === "tab_closed");
  await new Promise(setImmediate);
  await collector.cancel();
  await rejected;
  assert.ok(calls.removed.includes(100));
  assert.equal(open.size, 0);
  assert.equal(calls.messages.length, 0);
  assert.equal(api.tabs.onUpdated.size, 0);
  assert.equal(api.tabs.onRemoved.size, 0);
});

test("completion before listener registration is recovered without a new tab", async (t) => {
  const { calls, pages, api } = await installChrome(t, {
    loading: true, completedBeforeListener: true,
  });
  const result = await new ChromeTabCollector().collectSearch(
    { search_id: "race", url: pages[0].url }, 1000);
  assert.equal(result.listings.length, 2);
  assert.equal(calls.created.length, 1);
  assert.equal(api.tabs.onUpdated.size, 0);
  assert.equal(api.tabs.onRemoved.size, 0);
});

test("cancellation during hydration stops polling and closes the one inactive tab", async (t) => {
  const { pages, calls, open } = await installChrome(t, {
    prepareDocument: (document, page) => { document.node = { ...page, selectors: {
      'button[data-is-active]': page.selectors['button[data-is-active]'],
    } }; },
  });
  const collector = new ChromeTabCollector();
  const pending = collector.collectSearch({ search_id: "cancel-hydration", url: pages[0].url }, 1000);
  const rejected = assert.rejects(pending, (error) => error.code === "tab_closed");
  await new Promise(setImmediate);
  await collector.cancel();
  await rejected;
  assert.equal(open.size, 0);
  assert.equal(calls.created.length, 1);
});

test("cancellation during the final empty wait cannot complete as successful zero", async (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"] });
  const { pages, calls, open } = await installChrome(t, {
    prepareDocument: (document, page) => {
      document.node = { ...page, selectors: {
        'button[data-is-active]': page.selectors['button[data-is-active]'],
        '[data-testid="listing-count-msg"]': [{ text: "Мы нашли 0 объявлений" }],
      } };
    },
  });
  const collector = new ChromeTabCollector();
  const pending = collector.collectSearch({ search_id: "cancel-zero", url: pages[0].url }, 350);
  const rejected = assert.rejects(pending, (error) => error.code === "tab_closed");
  await new Promise(setImmediate);
  for (let poll = 0; poll < 3; poll += 1) {
    t.mock.timers.tick(100);
    await new Promise(setImmediate);
  }
  assert.equal(calls.messages.filter(({ message }) => message.command === "extract_current_page").length, 4);
  await collector.cancel();
  t.mock.timers.tick(50);
  await rejected;
  assert.equal(open.size, 0);
  assert.equal(calls.created.length, 1);
});

test("overlapping collection is rejected and sequential calls preserve one background tab", async (t) => {
  const { api, calls, pages } = await installChrome(t, { loading: true });
  const collector = new ChromeTabCollector();
  const first = collector.collectSearch({ search_id: "search", url: pages[0].url }, 1000);
  await new Promise(setImmediate);
  await assert.rejects(collector.collectDetail(pages[1].url, 1000),
    (error) => error.code === "navigation_error");
  assert.equal(calls.created.length, 1);
  api.tabs.onUpdated.emit(100, { status: "complete" });
  await first;
  const second = collector.collectDetail(pages[1].url, 1000);
  await new Promise(setImmediate);
  api.tabs.onUpdated.emit(101, { status: "complete" });
  await second;
  assert.equal(calls.maxOpen, 1);
  assert.deepEqual(calls.removed, [100, 101]);
});

test("background navigation timeout closes tab without extraction or focus fallback", async (t) => {
  const { api, calls, pages, open } = await installChrome(t, { loading: true });
  await assert.rejects(new ChromeTabCollector().collectDetail(pages[1].url, 25),
    (error) => error.code === "navigation_timeout");
  assert.deepEqual(calls.removed, [100]);
  assert.equal(calls.messages.length, 0);
  assert.equal(open.size, 0);
  assert.equal(api.tabs.onUpdated.size, 0);
  assert.equal(api.tabs.onRemoved.size, 0);
});

test("controller retains bounded retries, delay and traffic with real background collector", async (t) => {
  let attempts = 0;
  const { calls, pages, open } = await installChrome(t, {
    onMessage: async (_id, message) => {
      if (message.command === "extract_current_page" && message.sourceSearchId === undefined
          && ++attempts < 3) throw new Error("Transient Chrome navigation error");
    },
  });
  const sent = [];
  const delays = [];
  const transport = {
    async send(message) { sent.push(message); },
    async submitSummary(message) { return { listing_id: message.listing.listing_id, candidate_count: 2 }; },
    async requestDetailPlan(message) {
      return { run_id: message.run_id, listing_ids: ["fixture1"], target_processed_count: 1, max_detail_attempts: 3 };
    },
    async submitDetail(message) { return { listing_id: message.listing.listing_id, counts_toward_limit: true }; },
  };
  await new CollectorRunController(new ChromeTabCollector(), transport, Date.now,
    async (milliseconds) => { delays.push(milliseconds); }).start({
      type: "run_requested", protocol_version: "2.1", request_id: "run", run_id: "fixture-run",
      searches: [{ search_id: "search", url: pages[0].url }],
      deadline: new Date(Date.now() + 60_000).toISOString(), target_processed_count: 1,
      max_detail_attempts: 3, max_search_pages: 1, backfill_start_page: 2,
      navigation_timeout_ms: 1000, inter_detail_delay_ms: 3000,
    });
  assert.deepEqual(calls.created.map(({ url }) => url),
    [pages[0].url, pages[1].url, pages[1].url, pages[1].url]);
  assert.deepEqual(delays, [3000, 5000, 10000]);
  assert.equal(calls.maxOpen, 1);
  assert.equal(calls.messages.length, 8);
  assert.deepEqual(calls.removed, [100, 101, 102, 103]);
  assert.equal(open.size, 0);
  assert.equal(sent.at(-1).type, "run_completed");
  assert.equal(sent.at(-1).detail_accepted_count, 1);
    assert.equal(sent.at(-1).exhaustion_reason, "target_reached");
});


test("missing private controls permanently fail closed in the same inactive tab", async (t) => {
  const { pages, calls, open } = await installChrome(t, {
    prepareDocument: (document, page) => {
      document.node = structuredClone(page);
      delete document.node.selectors['button[data-is-active]'];
    },
  });
  await assert.rejects(new ChromeTabCollector().collectSearch(
    { search_id: "unverified", url: pages[0].url }, 1000),
  error => error.code === "private_scope_unverified");
  assert.equal(calls.created.length, 1);
  assert.equal(calls.created[0].active, false);
  assert.deepEqual(calls.removed, [100]);
  assert.equal(open.size, 0);
});

test("private controls hydrate in the same inactive tab before verified extraction", async (t) => {
  let document;
  let hydrated;
  let extractions = 0;
  const { pages, calls, open } = await installChrome(t, {
    prepareDocument: (current, page) => {
      document = current;
      hydrated = current.node;
      current.node = { ...page, selectors: {} };
    },
    onMessage: async (_id, message) => {
      if (message.command === "extract_current_page" && ++extractions === 3) {
        document.node = hydrated;
      }
    },
  });
  const result = await new ChromeTabCollector().collectSearch(
    { search_id: "private-hydration", url: pages[0].url }, 1000);
  assert.equal(result.private_active, true);
  assert.equal(result.business_active, false);
  assert.equal(result.all_active, false);
  assert.equal(result.listings.length, 2);
  assert.equal(extractions, 3);
  assert.equal(calls.created.length, 1);
  assert.equal(calls.maxOpen, 1);
  assert.deepEqual(calls.removed, [100]);
  assert.equal(open.size, 0);
});

test("contradictory selected private controls fail immediately without hydration retry", async (t) => {
  const { pages, calls, open } = await installChrome(t, {
    prepareDocument: (document, page) => {
      document.node = structuredClone(page);
      const business = document.node.selectors['button[data-is-active]']
        .find(control => control.text === "Бизнес");
      business.attributes["data-is-active"] = "true";
    },
  });
  await assert.rejects(new ChromeTabCollector().collectSearch(
    { search_id: "contradictory", url: pages[0].url }, 1000),
  error => error.code === "private_scope_unverified");
  assert.equal(calls.messages.filter(({ message }) => message.command === "extract_current_page").length, 1);
  assert.equal(calls.created.length, 1);
  assert.deepEqual(calls.removed, [100]);
  assert.equal(open.size, 0);
});

test("partial KZ controls hydrate before bundled inactive-tab extraction", async (t) => {
  let document;
  let hydrated;
  let extractions = 0;
  const { pages, calls, open } = await installChrome(t, {
    prepareDocument: (current, page) => {
      document = current;
      hydrated = structuredClone(page);
      hydrated.selectors['button[data-is-active]'] = structuredClone(locales.kk.controls);
      current.node = structuredClone(hydrated);
      current.node.selectors['button[data-is-active]'] = [structuredClone(locales.kk.controls[1])];
    },
    onMessage: async (_id, message) => {
      if (message.command === "extract_current_page" && ++extractions === 3) document.node = hydrated;
    },
  });
  const result = await new ChromeTabCollector().collectSearch(
    { search_id: "kk-hydration", url: pages[0].url }, 1000);
  assert.equal(result.private_active, true);
  assert.equal(result.listings.length, 2);
  assert.equal(extractions, 3);
  assert.equal(calls.created.length, 1);
  assert.equal(calls.created[0].active, false);
  assert.equal(calls.maxOpen, 1);
  assert.deepEqual(calls.removed, [100]);
  assert.equal(open.size, 0);
});

test("unrecognized private label remains pending then fails closed without summaries", async (t) => {
  const { pages, calls, open } = await installChrome(t, {
    prepareDocument: (document, page) => {
      document.node = structuredClone(page);
      document.node.selectors['button[data-is-active]'] = structuredClone(locales.kk.controls);
      document.node.selectors['button[data-is-active]'][2].text = "Жеке extra";
    },
  });
  await assert.rejects(new ChromeTabCollector().collectSearch(
    { search_id: "kk-unknown", url: pages[0].url }, 400),
  error => error.code === "private_scope_unverified");
  assert.ok(calls.messages.filter(({ message }) => message.command === "extract_current_page").length > 1);
  assert.equal(calls.created.length, 1);
  assert.deepEqual(calls.removed, [100]);
  assert.equal(open.size, 0);
});

test("mixed RU/KZ duplicate private controls fail immediately in bundled extraction", async (t) => {
  const { pages, calls, open } = await installChrome(t, {
    prepareDocument: (document, page) => {
      document.node = structuredClone(page);
      document.node.selectors['button[data-is-active]'] = [
        ...structuredClone(locales.kk.controls), structuredClone(locales.ru.controls[2]),
      ];
    },
  });
  await assert.rejects(new ChromeTabCollector().collectSearch(
    { search_id: "locale-duplicate", url: pages[0].url }, 1000),
  error => error.code === "private_scope_unverified");
  assert.equal(calls.messages.filter(({ message }) => message.command === "extract_current_page").length, 1);
  assert.equal(calls.created.length, 1);
  assert.deepEqual(calls.removed, [100]);
  assert.equal(open.size, 0);
});
