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

const locales = JSON.parse(await readFile(
  new URL("fixtures/olx_locale_variants.json", import.meta.url), "utf8"));
assert.equal(locales.capture.sanitized, true);

for (const locale of ["ru", "kk"]) {
  for (const name of ["olx_search_page.json", "olx_search_page2.json"]) {
    test(`${locale} private scope verifies exact semantic controls on ${name}`, async () => {
      const page = await loadFixture(name);
      const canonicalUrl = page.url;
      if (locale === "kk") {
        page.url = page.url.replace("www.olx.kz/", "www.olx.kz/kk/");
        for (const card of page.node.selectors['[data-testid="l-card"]']) {
          const linkSelector = 'a[href*="/d/obyavlenie/"]';
          const links = card.selectors[linkSelector];
          delete card.selectors[linkSelector];
          card.selectors['a[href*="/d/kk/obyavlenie/"]'] = links;
          for (const link of links) link.attributes.href = link.attributes.href.replace("/d/obyavlenie/", "/d/kk/obyavlenie/");
        }
      }
      const selector = 'button[data-is-active]';
      const controls = structuredClone(locales[locale].controls);
      const check = () => extractCurrentPage(page, page.url, "2026-10-03T00:00:00Z", "locale");
      page.node.selectors[selector] = controls;
      assert.deepEqual([check().private_active, check().business_active, check().all_active],
        [true, false, false]);
      assert.equal(check().page_url, canonicalUrl);
      assert.equal(check().listings.length, 2);
      assert.ok(check().listings.every(listing => listing.listing_url.includes("/d/obyavlenie/")));
      for (const index of [0, 1, 2]) {
        page.node.selectors[selector] = structuredClone(controls);
        page.node.selectors[selector][index].attributes['data-is-active'] = index === 2 ? "false" : "true";
        assert.throws(check, error => error.code === "private_scope_unverified" && !error.domPending);
      }
      for (const index of [0, 1, 2]) {
        for (const active of ["true", "false"]) {
          page.node.selectors[selector] = structuredClone(controls);
          const duplicate = structuredClone(locales[locale === "ru" ? "kk" : "ru"].controls[index]);
          duplicate.attributes['data-is-active'] = active;
          page.node.selectors[selector].push(duplicate);
          assert.throws(check, error => error.code === "private_scope_unverified" && !error.domPending);
        }
      }
      for (const index of [0, 1, 2]) {
        page.node.selectors[selector] = controls.filter((_, i) => i !== index);
        assert.throws(check, error => error.code === "private_scope_unverified" && error.domPending);
      }
      page.node.selectors[selector] = [
        { text: controls[1].text, attributes: { 'data-is-active': "true" } },
      ];
      assert.throws(check, error => error.code === "private_scope_unverified" && !error.domPending);
      page.node.selectors[selector] = [controls[2], structuredClone(controls[2])];
      assert.throws(check, error => error.code === "private_scope_unverified" && !error.domPending);
      page.node.selectors[selector] = [];
      assert.throws(check, error => error.code === "private_scope_unverified" && error.domPending);
      page.node.selectors[selector] = structuredClone(controls);
      for (const query of [null, "business", "all", "", "private,private"]) {
        const url = new URL(page.url);
        url.searchParams.delete("search[private_business]");
        if (query !== null) for (const value of query.split(",")) url.searchParams.append("search[private_business]", value);
        assert.throws(() => extractCurrentPage(page, url.href, "2026-10-03T00:00:00Z", "locale"),
          error => error.code === "private_scope_unverified" && !error.domPending);
      }
      page.node.selectors[selector] = controls.map(control => ({
        ...control, text: ` \n${control.text.toUpperCase().replaceAll(" ", "\u00a0\t")}  `,
      }));
      assert.equal(check().private_active, true);
      page.node.selectors[selector][2].text = `${controls[2].text} extra`;
      assert.throws(check, error => error.code === "private_scope_unverified");
    });
  }
  test(`${locale} explicit account labels preserve private, business dominance and unknown metadata`, async () => {
    const page = await loadFixture("olx_detail_page.json");
    const canonicalUrl = page.url;
    if (locale === "kk") page.url = page.url.replace("/d/obyavlenie/", "/d/kk/obyavlenie/");
    const selector = '[data-testid="ad-parameters-container"] p';
    const check = () => extractCurrentPage(page, page.url, "2026-10-03T00:00:00Z");
    for (const label of [locales[locale].private_detail, ` ${locales[locale].private_detail.toUpperCase().replaceAll(" ", "\n\t")} `]) {
      page.node.selectors[selector] = [{ text: label }];
      assert.equal(check().seller_account_type, "private");
      assert.equal(check().listing_url, canonicalUrl);
      assert.equal(check().listing_id, "fixture1");
    }
    page.node.selectors[selector].push({ text: locales[locale].business_detail });
    assert.equal(check().seller_account_type, "business");
    page.node.selectors[selector] = [{ text: locales[locale].business_detail }];
    assert.equal(check().seller_account_type, "business");
    for (const labels of [[], ["Unknown"], [`${locales[locale].private_detail} extra`], ["Бизнес extra"]]) {
      page.node.selectors[selector] = labels.map(text => ({ text }));
      assert.equal(check().seller_account_type, "unknown");
    }
  });
}

test("KZ pagination canonicalizes only the verified locale while retaining query and city proof", async () => {
  const page = await loadFixture("olx_search_page.json");
  const url = new URL(page.url.replace("www.olx.kz/", "www.olx.kz/kk/"));
  page.node.selectors['button[data-is-active]'] = structuredClone(locales.kk.controls);
  const next = new URL(url);
  next.searchParams.set("page", "2");
  page.node.selectors['[data-testid="pagination-forward"]'] = [{ attributes: { href: next.href } }];
  const check = () => extractCurrentPage(page, url.href, "2026-10-03T00:00:00Z", "kk");
  assert.equal(check().next_page_url, next.href.replace("www.olx.kz/kk/", "www.olx.kz/"));
  for (const path of ["/kk/other-city/", "/en/list/q-notebook/"]) {
    next.pathname = path;
    page.node.selectors['[data-testid="pagination-forward"]'][0].attributes.href = next.href;
    assert.throws(check, error => error.code === "private_scope_unverified");
  }
});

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
  assert.equal(result.seller_account_type, "private");
  assert.equal(result.seller_display_name, "Example Seller");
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
    page.node.selectors = { 'button[data-is-active]': page.node.selectors['button[data-is-active]'],
      '[data-testid="listing-count-msg"]': [{ text: countText }] };
    if (countText === "Мы нашли 0 объявлений") {
      assert.equal(extractCurrentPage(page, page.url, "2026-10-02T00:00:00Z", "zero").listings.length, 0);
    } else {
      assert.throws(() => extractCurrentPage(page, page.url, "2026-10-02T00:00:00Z", "positive"),
        (error) => error.code === "selector_contract_changed");
    }
  }
  page.node.selectors = { 'button[data-is-active]': page.node.selectors['button[data-is-active]'] };
  assert.throws(() => extractCurrentPage(page, `${page.url}&page=2`, "2026-10-02T00:00:00Z", "later"),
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


test("private scope requires URL and exact selected controls on every page", async () => {
  for (const name of ["olx_search_page.json", "olx_search_page2.json"]) {
    const page = await loadFixture(name);
    const original = structuredClone(page.node.selectors);
    const check = () => extractCurrentPage(page, page.url, "2026-10-03T00:00:00Z", "private");
    assert.equal(check().private_active, true);
    for (const index of [0, 1, 2]) {
      page.node.selectors = structuredClone(original);
      page.node.selectors['button[data-is-active]'][index].attributes['data-is-active'] =
        index === 1 ? "false" : "true";
      assert.throws(check, (error) => error.code === "private_scope_unverified");
    }
    page.node.selectors = structuredClone(original);
    page.node.selectors['button[data-is-active]'].push(
      structuredClone(page.node.selectors['button[data-is-active]'][1]));
    assert.throws(check, (error) => error.code === "private_scope_unverified");
    page.node.selectors = original;
    assert.throws(() => extractCurrentPage(page,
      page.url.replace("=private", "=business"), "2026-10-03T00:00:00Z", "private"),
    (error) => error.code === "private_scope_unverified");
  }
});

test("pagination preserves category city price sorting and private scope", async () => {
  const page = await loadFixture("olx_search_page.json");
  const url = new URL(page.url);
  url.searchParams.set("search[order]", "created_at:desc");
  url.searchParams.set("search[filter_float_price:from]", "100000");
  url.searchParams.set("search[filter_float_price:to]", "130000");
  const next = new URL(url);
  next.searchParams.set("page", "2");
  page.node.selectors['[data-testid="pagination-forward"]'] = [
    { attributes: { href: next.href } },
  ];
  assert.equal(extractCurrentPage(page, url.href, "2026-10-03T00:00:00Z", "private").next_page_url, next.href);
  for (const changed of ["business", "all"]) {
    const invalid = new URL(next);
    invalid.searchParams.set("search[private_business]", changed);
    page.node.selectors['[data-testid="pagination-forward"]'][0].attributes.href = invalid.href;
    assert.throws(() => extractCurrentPage(page, url.href, "2026-10-03T00:00:00Z", "private"),
      (error) => error.code === "private_scope_unverified");
  }
  const skipped = new URL(next);
  skipped.searchParams.set("page", "3");
  page.node.selectors['[data-testid="pagination-forward"]'][0].attributes.href = skipped.href;
  assert.throws(() => extractCurrentPage(page, url.href, "2026-10-03T00:00:00Z", "private"),
    (error) => error.code === "private_scope_unverified");
});

test("seller display name is optional and explicit business is source truth", async () => {
  const page = await loadFixture("olx_detail_page.json");
  const selector = '[data-testid="user-profile-user-name"]';
  page.node.selectors[selector] = [];
  let result = extractCurrentPage(page, page.url, "2026-10-03T00:00:00Z");
  assert.equal(result.seller_display_name, null);
  page.node.selectors['[data-testid="ad-parameters-container"] p'] = [{ text: "Бизнес" }];
  result = extractCurrentPage(page, page.url, "2026-10-03T00:00:00Z");
  assert.equal(result.seller_account_type, "business");
  page.node.selectors[selector] = [{ text: "x".repeat(129) }];
  assert.throws(() => extractCurrentPage(page, page.url, "2026-10-03T00:00:00Z"),
    (error) => error.code === "selector_contract_changed");
});


test("explicit Business wins a contradictory private account-type assertion", async () => {
  const page = await loadFixture("olx_detail_page.json");
  page.node.selectors['[data-testid="ad-parameters-container"] p'] = [
    { text: "Частное лицо" }, { text: "Бизнес" },
  ];
  const detail = extractCurrentPage(page, page.url, "2026-10-03T00:00:00Z");
  assert.equal(detail.seller_account_type, "business");
});
