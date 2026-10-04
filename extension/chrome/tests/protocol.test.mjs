import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { OLX_PARSER_CONTRACT_VERSION } from "../dist/olx_extractor.js";
import { CLIENT_VERSION, PROTOCOL_VERSION, buildHello, parseServerMessage } from "../dist/protocol.js";

test("buildHello creates a versioned strict envelope", () => {
  const message = buildHello("a".repeat(32), "0.2.4", "x".repeat(32), "request-one");
  assert.equal(message.type, "hello");
  assert.equal(message.protocol_version, "2.1");
  assert.equal(message.collector_contract_version, "summary-detail-plan-v2");
  assert.equal(message.client_build_id, "cookie-fresh-collector-0.2.4-plan-v2");
  assert.deepEqual(message.capabilities, ["summary_phase", "ordered_detail_plan", "multi_page_discovery", "skippable_detail", "private_scope_verified", "separate_budgets"]);
  assert.equal(message.request_id, "request-one");
});

test("parseServerMessage rejects incompatible versions", () => {
  assert.throws(() => buildHello("a".repeat(32), "0.2.0", "x".repeat(32), "stale"));
  assert.throws(() => buildHello("a".repeat(32), "0.2.1", "x".repeat(32), "stale-active-tab"));
  assert.throws(() => buildHello("a".repeat(32), "0.2.2", "x".repeat(32), "stale-brand"));
  assert.throws(() => buildHello("a".repeat(32), "0.2.3", "x".repeat(32), "stale-v1"));
  assert.throws(() => parseServerMessage(JSON.stringify({ type: "pong", protocol_version: "2.0", request_id: "old" })));
  assert.throws(() =>
    parseServerMessage(
      JSON.stringify({ type: "pong", protocol_version: "1.0", request_id: "request-one" }),
    ),
  );
  assert.throws(() =>
    parseServerMessage(
      JSON.stringify({ type: "pong", protocol_version: "1.1", request_id: "request-one" }),
    ),
  );
});

test("shared schema versions match the built extension", async () => {
  const schemaPath = new URL("../../../protocol/chrome_collector_v2.schema.json", import.meta.url);
  const schema = JSON.parse(await readFile(schemaPath, "utf8"));
  assert.equal(schema.$defs.HelloMessage.properties.protocol_version.const, PROTOCOL_VERSION);
  const manifest = JSON.parse(await readFile(new URL("../dist/manifest.json", import.meta.url), "utf8"));
  const packageInfo = JSON.parse(await readFile(new URL("../package.json", import.meta.url), "utf8"));
  const hello = buildHello("a".repeat(32), manifest.version, "x".repeat(32), "versions");
  const properties = schema.$defs.HelloMessage.properties;
  assert.equal(packageInfo.version, hello.client_version);
  assert.equal(CLIENT_VERSION, hello.client_version);
  assert.equal(properties.client_version.const, hello.client_version);
  assert.equal(properties.client_build_id.const, hello.client_build_id);
  assert.equal(properties.collector_contract_version.const, hello.collector_contract_version);
  assert.equal(
    schema.$defs.ListingSummaryMessage.properties.parser_contract_version.const,
    OLX_PARSER_CONTRACT_VERSION,
  );
  assert.equal(
    schema.$defs.ListingDetailMessage.properties.parser_contract_version.const,
    OLX_PARSER_CONTRACT_VERSION,
  );
});

test("parseServerMessage accepts a bounded OLX run request", () => {
  const message = parseServerMessage(
    JSON.stringify({
      type: "run_requested",
      protocol_version: "2.1",
      request_id: "request-one",
      run_id: "run-one",
      searches: [{ search_id: "gaming", url: "https://www.olx.kz/list/q-rtx/?search%5Bprivate_business%5D=private" }],
      deadline: "2026-09-07T12:00:00Z",
      target_processed_count: 25,
      max_detail_attempts: 52,
      max_search_pages: 4,
      backfill_start_page: 2,
      navigation_timeout_ms: 30_000,
      inter_detail_delay_ms: 3_000,
    }),
  );
  assert.equal(message.type, "run_requested");
  assert.equal(message.searches[0].search_id, "gaming");
});

test("parseServerMessage rejects a run request outside the OLX origin", () => {
  assert.throws(() =>
    parseServerMessage(
      JSON.stringify({
        type: "run_requested",
        protocol_version: "2.1",
        request_id: "request-one",
        run_id: "run-one",
        searches: [{ search_id: "bad", url: "https://example.com/list" }],
        deadline: "2026-09-07T12:00:00Z",
        target_processed_count: 25,
      max_detail_attempts: 52,
      max_search_pages: 4,
      backfill_start_page: 2,
        navigation_timeout_ms: 30_000,
        inter_detail_delay_ms: 3_000,
      }),
    ),
  );
});

test("parseServerMessage rejects unknown fields and deadlines without timezone", () => {
  assert.throws(() =>
    parseServerMessage(
      JSON.stringify({
        type: "pong",
        protocol_version: "2.1",
        request_id: "request-one",
        unexpected: true,
      }),
    ),
  );
  assert.throws(() =>
    parseServerMessage(
      JSON.stringify({
        type: "run_requested",
        protocol_version: "2.1",
        request_id: "request-one",
        run_id: "run-one",
        searches: [{ search_id: "gaming", url: "https://www.olx.kz/list/q-rtx/?search%5Bprivate_business%5D=private" }],
        deadline: "2026-09-07T12:00:00",
        target_processed_count: 25,
      max_detail_attempts: 52,
      max_search_pages: 4,
      backfill_start_page: 2,
        navigation_timeout_ms: 30_000,
        inter_detail_delay_ms: 3_000,
      }),
    ),
  );
});

test("detail plan parser rejects duplicate IDs, excess budget, and old disposition", () => {
  const plan = { type: "detail_plan", protocol_version: "2.1", request_id: "reply",
    run_id: "run-one", reply_to: "phase", listing_ids: ["id1"], target_processed_count: 1, max_detail_attempts: 1 };
  assert.deepEqual(parseServerMessage(JSON.stringify(plan)).listing_ids, ["id1"]);
  assert.throws(() => parseServerMessage(JSON.stringify({ ...plan, listing_ids: ["id1", "id1"] })));
  assert.throws(() => parseServerMessage(JSON.stringify({ ...plan, listing_ids: ["id1", "id2"] })));
  assert.throws(() => parseServerMessage(JSON.stringify({ ...plan, type: "listing_disposition" })));
});


test("v2 budgets are separate and old overloaded fields fail closed", () => {
  const request = {
    type: "run_requested", protocol_version: "2.1", request_id: "budgets", run_id: "run",
    searches: [{ search_id: "city", url: "https://www.olx.kz/list/q-laptop/?search%5Bprivate_business%5D=private" }],
    deadline: "2026-10-03T12:00:00Z", target_processed_count: 50,
    max_detail_attempts: 102, max_search_pages: 8, backfill_start_page: 9,
    navigation_timeout_ms: 30000, inter_detail_delay_ms: 3000,
  };
  const parsed = parseServerMessage(JSON.stringify(request));
  assert.equal(parsed.target_processed_count, 50);
  assert.equal(parsed.max_detail_attempts, 102);
  assert.equal(parsed.max_search_pages, 8);
  assert.equal(parsed.backfill_start_page, 9);
  for (const extra of [{ max_detail_pages: 50 }, { minimum_delay_ms: 10000 }]) {
    assert.throws(() => parseServerMessage(JSON.stringify({ ...request, ...extra })));
  }
  for (const changed of [{ max_detail_attempts: 49 }, { max_search_pages: 13 },
      { backfill_start_page: 1 }, { target_processed_count: 101 }]) {
    assert.throws(() => parseServerMessage(JSON.stringify({ ...request, ...changed })));
  }
  for (const url of ["https://www.olx.kz/list/q-laptop/",
      "https://www.olx.kz/list/q-laptop/?search%5Bprivate_business%5D=business",
      "https://www.olx.kz/list/q-laptop/?search%5Bprivate_business%5D=private&search%5Bprivate_business%5D=business"]) {
    assert.throws(() => parseServerMessage(JSON.stringify({ ...request, searches: [{ search_id: "city", url }] })));
  }
});
