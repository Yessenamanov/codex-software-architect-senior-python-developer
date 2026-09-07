import assert from "node:assert/strict";
import test from "node:test";

import { buildHello, parseServerMessage } from "../dist/protocol.js";

test("buildHello creates a versioned strict envelope", () => {
  const message = buildHello("a".repeat(32), "0.1.0", "x".repeat(32), "request-one");
  assert.equal(message.type, "hello");
  assert.equal(message.protocol_version, "1.0");
  assert.equal(message.request_id, "request-one");
});

test("parseServerMessage rejects incompatible versions", () => {
  assert.throws(() =>
    parseServerMessage(
      JSON.stringify({ type: "pong", protocol_version: "2.0", request_id: "request-one" }),
    ),
  );
});

test("parseServerMessage accepts a bounded OLX run request", () => {
  const message = parseServerMessage(
    JSON.stringify({
      type: "run_requested",
      protocol_version: "1.0",
      request_id: "request-one",
      run_id: "run-one",
      searches: [{ search_id: "gaming", url: "https://www.olx.kz/list/q-rtx/" }],
      deadline: "2026-09-07T12:00:00Z",
      max_detail_pages: 25,
      navigation_timeout_ms: 30_000,
      minimum_delay_ms: 2_000,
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
        protocol_version: "1.0",
        request_id: "request-one",
        run_id: "run-one",
        searches: [{ search_id: "bad", url: "https://example.com/list" }],
        deadline: "2026-09-07T12:00:00Z",
        max_detail_pages: 25,
        navigation_timeout_ms: 30_000,
        minimum_delay_ms: 2_000,
      }),
    ),
  );
});

test("parseServerMessage rejects unknown fields and deadlines without timezone", () => {
  assert.throws(() =>
    parseServerMessage(
      JSON.stringify({
        type: "pong",
        protocol_version: "1.0",
        request_id: "request-one",
        unexpected: true,
      }),
    ),
  );
  assert.throws(() =>
    parseServerMessage(
      JSON.stringify({
        type: "run_requested",
        protocol_version: "1.0",
        request_id: "request-one",
        run_id: "run-one",
        searches: [{ search_id: "gaming", url: "https://www.olx.kz/list/q-rtx/" }],
        deadline: "2026-09-07T12:00:00",
        max_detail_pages: 25,
        navigation_timeout_ms: 30_000,
        minimum_delay_ms: 2_000,
      }),
    ),
  );
});
