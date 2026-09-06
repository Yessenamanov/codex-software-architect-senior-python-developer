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
