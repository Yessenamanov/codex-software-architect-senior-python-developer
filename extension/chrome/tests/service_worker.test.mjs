import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const token = "x".repeat(32);
let workerImport = 0;

async function worker(t) {
  const originals = Object.fromEntries(
    ["chrome", "WebSocket", "setInterval", "clearInterval"].map((key) => [key, globalThis[key]]),
  );
  t.after(() => {
    for (const [key, value] of Object.entries(originals)) {
      if (value === undefined) delete globalThis[key];
      else globalThis[key] = value;
    }
  });
  const listeners = {};
  const alarms = new Map();
  const sockets = [];
  const stored = { pairingToken: token };
  globalThis.chrome = {
    runtime: {
      id: "a".repeat(32),
      onInstalled: { addListener: (callback) => { listeners.installed = callback; } },
      onStartup: { addListener: (callback) => { listeners.startup = callback; } },
      onMessage: { addListener: (callback) => { listeners.message = callback; } },
    },
    storage: { local: {
      get: async () => ({ ...stored }),
      set: async (items) => Object.assign(stored, items),
    } },
    alarms: {
      onAlarm: { addListener: (callback) => { listeners.alarm = callback; } },
      clear: async (name) => alarms.delete(name),
      create: (name, info) => alarms.set(name, info),
    },
  };
  globalThis.setInterval = () => 1;
  globalThis.clearInterval = () => {};
  globalThis.WebSocket = class {
    static CONNECTING = 0;
    static OPEN = 1;
    readyState = 0;
    sent = [];
    listeners = {};
    constructor(url) { this.url = url; sockets.push(this); }
    addEventListener(name, callback) { this.listeners[name] = callback; }
    emit(name, event = {}) { this.listeners[name]?.(event); }
    open() { this.readyState = 1; this.emit("open"); }
    send(payload) { this.sent.push(JSON.parse(payload)); }
    close(code = 1000, reason = "") {
      this.readyState = 3;
      this.emit("close", { code, reason });
    }
    ack(protocol = "2.1") {
      this.emit("message", { data: JSON.stringify({ type: "hello_ack",
        protocol_version: protocol, request_id: this.sent[0].request_id, server_version: "0.2.3" }) });
    }
  };
  await import(`../dist/service_worker.js?case=${++workerImport}`);
  await Promise.resolve();
  return {
    sockets, alarms, listeners, stored,
    status: () => {
      let response;
      listeners.message({ command: "collector_status" }, {}, (value) => { response = value; });
      return response;
    },
    reconnect: async () => {
      listeners.alarm({ name: "collector-reconnect" });
      await Promise.resolve();
    },
  };
}

test("stored pairing on worker reload sends manifest identity and authenticates", async (t) => {
  const state = await worker(t);
  state.sockets[0].open();
  const manifest = JSON.parse(await readFile(new URL("../dist/manifest.json", import.meta.url), "utf8"));
  assert.equal(state.sockets[0].sent[0].client_version, manifest.version);
  assert.equal(state.sockets[0].sent[0].token, token);
  state.sockets[0].ack();
  assert.equal(state.status().status, "connected");
  assert.equal(state.alarms.size, 0);
  state.listeners.startup();
  state.listeners.installed();
  await Promise.resolve();
  assert.equal(state.sockets.length, 1);
});

test("desktop unavailable then restarted reconnects with stored pairing", async (t) => {
  const state = await worker(t);
  state.sockets[0].emit("error");
  state.sockets[0].close(1006);
  assert.doesNotMatch(state.status().detail, /устарела/);
  assert.equal(state.alarms.size, 1);
  await state.reconnect();
  state.sockets[1].open();
  state.sockets[1].ack();
  assert.equal(state.status().status, "connected");
  state.sockets[1].close(1001, "desktop restarting");
  await state.reconnect();
  state.sockets[2].open();
  state.sockets[2].ack();
  assert.equal(state.status().status, "connected");
  assert.equal(state.stored.pairingToken, token);
});

test("malformed handshake response retries without permanently claiming old extension", async (t) => {
  const state = await worker(t);
  state.sockets[0].open();
  state.sockets[0].emit("message", { data: "temporarily unavailable" });
  assert.doesNotMatch(state.status().detail, /устарела/);
  assert.equal(state.alarms.size, 1);
  await state.reconnect();
  state.sockets[1].open();
  state.sockets[1].ack();
  assert.equal(state.status().status, "connected");
});

test("explicit incompatible protocol stops automatic reconnect", async (t) => {
  const state = await worker(t);
  state.sockets[0].open();
  state.sockets[0].ack("2.0");
  assert.match(state.status().detail, /устарела/);
  assert.equal(state.alarms.size, 0);
  await state.reconnect();
  assert.equal(state.sockets.length, 1);
});

test("server rejects stale identity distinctly from invalid pairing", async (t) => {
  const state = await worker(t);
  state.sockets[0].open();
  state.sockets[0].close(1008, "incompatible collector extension");
  assert.match(state.status().detail, /устарела/);
  assert.equal(state.alarms.size, 0);
  await state.reconnect();
  assert.equal(state.sockets.length, 1);
});

test("invalid pairing is terminal without claiming old extension", async (t) => {
  const state = await worker(t);
  state.sockets[0].open();
  state.sockets[0].close(1008, "authentication failed");
  assert.doesNotMatch(state.status().detail, /устарела/);
  assert.equal(state.alarms.size, 0);
});

test("late acknowledgement from replaced pairing cannot mark current socket connected", async (t) => {
  const state = await worker(t);
  const previous = state.sockets[0];
  previous.open();
  const result = await new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "y".repeat(32) }, {}, resolve);
  });
  assert.deepEqual(result, { ok: true });
  assert.equal(state.sockets.length, 2);
  previous.ack();
  assert.equal(state.status().status, "connecting");
  state.sockets[1].open();
  assert.equal(state.sockets[1].sent[0].token, "y".repeat(32));
  state.sockets[1].ack();
  assert.equal(state.status().status, "connected");
});
