import assert from "node:assert/strict";
import test from "node:test";

import {
  SOCKET_CONNECTING,
  SOCKET_OPEN,
  isIncompatibleHandshakeClose,
  shouldReuseCollectorSocket,
} from "../dist/connection_policy.js";

test("same pairing token reuses a connecting socket", () => {
  assert.equal(
    shouldReuseCollectorSocket("token-a", "token-a", SOCKET_CONNECTING),
    true,
  );
});

test("incompatible handshake is terminal while authentication errors remain distinct", () => {
  assert.equal(isIncompatibleHandshakeClose(1008, "incompatible collector extension"), true);
  assert.equal(isIncompatibleHandshakeClose(1008, "invalid collector message"), true);
  assert.equal(isIncompatibleHandshakeClose(1008, "authentication failed"), false);
  assert.equal(isIncompatibleHandshakeClose(1006, ""), false);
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
