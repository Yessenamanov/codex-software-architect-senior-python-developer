import assert from "node:assert/strict";
import test from "node:test";

import {
  SOCKET_CONNECTING,
  SOCKET_OPEN,
  shouldReuseCollectorSocket,
} from "../dist/connection_policy.js";

test("same pairing token reuses a connecting socket", () => {
  assert.equal(
    shouldReuseCollectorSocket("token-a", "token-a", SOCKET_CONNECTING),
    true,
  );
});

test("same pairing token reuses an open socket", () => {
  assert.equal(shouldReuseCollectorSocket("token-a", "token-a", SOCKET_OPEN), true);
});

test("closed or closing sockets are replaceable", () => {
  assert.equal(shouldReuseCollectorSocket("token-a", "token-a", 2), false);
  assert.equal(shouldReuseCollectorSocket("token-a", "token-a", 3), false);
  assert.equal(shouldReuseCollectorSocket("token-a", "token-a", undefined), false);
});

test("a changed pairing token replaces even an active socket", () => {
  assert.equal(
    shouldReuseCollectorSocket("token-a", "token-b", SOCKET_CONNECTING),
    false,
  );
  assert.equal(shouldReuseCollectorSocket("token-a", "token-b", SOCKET_OPEN), false);
});
