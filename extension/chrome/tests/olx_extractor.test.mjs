import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import {
  ExtractionError,
  OLX_PARSER_CONTRACT_VERSION,
  extractCurrentPage,
} from "../dist/olx_extractor.js";

class FixtureElement {
  constructor(node = {}) {
    this.node = node;
  }

  get textContent() {
    return typeof this.node.text === "string" ? this.node.text : null;
  }

  getAttribute(name) {
    const value = this.node.attributes?.[name];
    return typeof value === "string" ? value : null;
  }

  querySelector(selector) {
    const match = this.node.selectors?.[selector]?.[0];
    return match === undefined ? null : new FixtureElement(match);
  }

  querySelectorAll(selector) {
    return (this.node.selectors?.[selector] ?? []).map((node) => new FixtureElement(node));
  }
}

class FixturePage extends FixtureElement {
  constructor(page) {
    super(page);
    this.title = page.title;
    this.bodyText = page.body_text;
    this.url = page.url;
  }
}

async function loadFixture(name) {
  const raw = await readFile(new URL(`fixtures/${name}`, import.meta.url), "utf8");
  const fixture = JSON.parse(raw);
  assert.equal(fixture.capture.sanitized, true);
  return new FixturePage(fixture.page);
}

test("extracts sanitized real-search contract and preserves explicit unknown price", async () => {
  const page = await loadFixture("olx_search_page.json");
  const result = extractCurrentPage(page, page.url, "2026-09-07T10:00:00.000Z", "search-1");

  assert.equal(result.kind, "search");
  assert.equal(result.parser_contract_version, OLX_PARSER_CONTRACT_VERSION);
  assert.equal(result.listings.length, 2);
  assert.deepEqual(result.listings[0], {
    listing_id: "fixture1",
    listing_url: "https://www.olx.kz/d/obyavlenie/example-notebook-one-IDfixture1.html",
    title: "Example Notebook One",
    price_text: "175 000 KZT",
    location_date_text: "Example City - today",
    preview_image_url: "https://fixture.apollo.olxcdn.com/notebook-one.jpg",
  });
  assert.equal(result.listings[1].price_text, null);
  assert.equal(result.listings[1].listing_url.includes("?"), false);
});

test("extracts sanitized real-detail contract without seller contact data", async () => {
  const page = await loadFixture("olx_detail_page.json");
  const result = extractCurrentPage(page, page.url, "2026-09-07T10:00:00.000Z");

  assert.equal(result.kind, "detail");
  assert.equal(result.listing_id, "fixture1");
  assert.equal(result.description, "Intel Core i5, 16 GB RAM, 512 GB SSD.");
  assert.deepEqual(result.photo_urls, [
    "https://fixture.apollo.olxcdn.com/notebook-one-1.jpg",
    "https://fixture.apollo.olxcdn.com/notebook-one-2.jpg",
  ]);
  assert.equal(JSON.stringify(result).includes("seller"), false);
  assert.equal(JSON.stringify(result).includes("phone"), false);
});

test("drops image URLs outside the observed OLX CDN", async () => {
  const detail = await loadFixture("olx_detail_page.json");
  const photoSelector = '[data-testid="ad-photo"] img';
  detail.node.selectors[photoSelector].push({
    attributes: { src: "https://attacker.example/tracking.jpg" },
  });

  const result = extractCurrentPage(detail, detail.url, "2026-09-08T08:00:00.000Z");

  assert.equal(result.kind, "detail");
  assert.equal(result.photo_urls.some((url) => url.includes("attacker.example")), false);
  assert.equal(result.photo_urls.length, 2);
});

test("stops on broad search selector drift", async () => {
  const page = await loadFixture("olx_search_selector_drift.json");
  assert.throws(
    () => extractCurrentPage(page, page.url, "2026-09-07T10:00:00.000Z", "search-1"),
    (error) => error instanceof ExtractionError && error.code === "selector_contract_changed",
  );
});

test("only explicit zero count supports empty extraction, never an unhydrated later page", async () => {
  const page = await loadFixture("olx_search_page.json");
  for (const countText of ["Мы нашли 0 объявлений", "Мы нашли 92 объявления", "We found 1,000 listings"]) {
    page.node.selectors = { '[data-testid="listing-count-msg"]': [{ text: countText }] };
    if (countText === "Мы нашли 0 объявлений") {
      assert.equal(extractCurrentPage(page, page.url, "2026-10-02T00:00:00Z", "zero").listings.length, 0);
    } else {
      assert.throws(() => extractCurrentPage(page, page.url, "2026-10-02T00:00:00Z", "positive"),
        (error) => error.code === "selector_contract_changed");
    }
  }
  page.node.selectors = {};
  assert.throws(() => extractCurrentPage(page, `${page.url}?page=2`, "2026-10-02T00:00:00Z", "later"),
    (error) => error.code === "selector_contract_changed");
});

test("rejects one malformed card without failing an otherwise valid search page", async () => {
  const page = await loadFixture("olx_search_page.json");
  const cardSelector = '[data-testid="l-card"]';
  const linkSelector = 'a[href*="/d/obyavlenie/"]';
  const original = page.node.selectors[cardSelector][0];
  const cards = Array.from({ length: 5 }, (_, index) => {
    const copy = structuredClone(original);
    copy.selectors[linkSelector][0].attributes.href =
      `/d/obyavlenie/example-${index}-IDvalid${index}.html`;
    return copy;
  });
  cards.push({ text: "malformed", selectors: {} });
  page.node.selectors[cardSelector] = cards;

  const result = extractCurrentPage(page, page.url, "2026-09-07T10:00:00.000Z", "search-1");

  assert.equal(result.listings.length, 5);
  assert.equal(result.rejected_card_count, 1);
});

test("reports access, captcha, login, identity, and missing required fields with stable codes", async () => {
  const detail = await loadFixture("olx_detail_page.json");
  const cases = [
    [new FixturePage({ ...detail.node, title: "CAPTCHA", body_text: "I am not a robot" }), detail.url, "captcha_required"],
    [new FixturePage({ ...detail.node, title: "Access denied", body_text: "error 403" }), detail.url, "access_denied"],
    [detail, "https://www.olx.kz/account/login", "login_required"],
    [detail, "https://evil.example/d/obyavlenie/x-IDfixture1.html", "listing_identity_mismatch"],
    [new FixturePage({ ...detail.node, selectors: {} }), detail.url, "selector_contract_changed"],
  ];
  for (const [page, url, code] of cases) {
    assert.throws(
      () => extractCurrentPage(page, url, "2026-09-07T10:00:00.000Z", "search-1"),
      (error) => error instanceof ExtractionError && error.code === code,
    );
  }
});

test("built manifest loads the bundled content script without web-accessible code", async () => {
  const manifest = JSON.parse(await readFile(new URL("../dist/manifest.json", import.meta.url), "utf8"));
  const contentScript = await readFile(
    new URL("../dist/content_script.js", import.meta.url),
    "utf8",
  );
  assert.deepEqual(manifest.content_scripts, [
    {
      matches: ["https://www.olx.kz/*"],
      js: ["content_script.js"],
      run_at: "document_idle",
    },
  ]);
  assert.equal(manifest.web_accessible_resources, undefined);
  assert.deepEqual(manifest.permissions, ["alarms", "storage", "tabs"]);
  assert.match(contentScript, /chrome\.runtime\.onMessage\.addListener/);
  assert.doesNotMatch(contentScript, /\bimport\s*(?:\(|\{|\*)/);
});
