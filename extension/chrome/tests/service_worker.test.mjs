import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const token = "x".repeat(32);
let workerImport = 0;

async function worker(t, {
  deferFirstPairingRead = false,
  deferPairingWrites = false,
  failPairingWrites = [],
} = {}) {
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
  const pairingWrites = [];
  const stored = { pairingToken: token };
  let resolveFirstPairingRead;
  let pairingReadCount = 0;
  globalThis.chrome = {
    runtime: {
      id: "a".repeat(32),
      onInstalled: { addListener: (callback) => { listeners.installed = callback; } },
      onStartup: { addListener: (callback) => { listeners.startup = callback; } },
      onMessage: { addListener: (callback) => { listeners.message = callback; } },
    },
    storage: { local: {
      get: async () => {
        pairingReadCount += 1;
        const snapshot = { ...stored };
        if (deferFirstPairingRead && pairingReadCount === 1) {
          return new Promise((resolve) => { resolveFirstPairingRead = () => resolve(snapshot); });
        }
        return snapshot;
      },
      set: async (items) => {
        if (failPairingWrites.includes(items.pairingToken)) {
          throw new Error("storage write failed");
        }
        if (deferPairingWrites) {
          return new Promise((resolve) => {
            pairingWrites.push({
              token: items.pairingToken,
              complete: () => {
                Object.assign(stored, items);
                resolve();
              },
            });
          });
        }
        Object.assign(stored, items);
      },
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
    sockets, alarms, listeners, stored, pairingWrites,
    resolveFirstPairingRead: () => resolveFirstPairingRead?.(),
    releasePairingWrite: (pairingToken) => {
      const index = pairingWrites.findIndex((write) => write.token === pairingToken);
      if (index >= 0) pairingWrites.splice(index, 1)[0].complete();
    },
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

test("stale stored-pairing read cannot replace a newer pair command", async (t) => {
  const state = await worker(t, { deferFirstPairingRead: true });
  const result = await new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "y".repeat(32) }, {}, resolve);
  });
  assert.deepEqual(result, { ok: true });
  assert.equal(state.sockets.length, 1);

  state.resolveFirstPairingRead();
  await Promise.resolve();
  await Promise.resolve();

  assert.equal(state.stored.pairingToken, "y".repeat(32));
  assert.equal(state.sockets.length, 1);
  assert.equal(state.status().status, "connecting");
  state.sockets[0].open();
  assert.equal(state.sockets[0].sent[0].token, "y".repeat(32));
});

test("stored-pairing read cannot connect old token while replacement write is pending", async (t) => {
  const state = await worker(t, {
    deferFirstPairingRead: true,
    deferPairingWrites: true,
  });
  const pairY = new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "y".repeat(32) }, {}, resolve);
  });
  state.resolveFirstPairingRead();
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(state.sockets.length, 0);

  state.releasePairingWrite("y".repeat(32));
  assert.deepEqual(await pairY, { ok: true });
  assert.equal(state.stored.pairingToken, "y".repeat(32));
  assert.equal(state.sockets.length, 1);
  state.sockets[0].open();
  assert.equal(state.sockets[0].sent[0].token, "y".repeat(32));
});

test("overlapping pair commands persist and connect only the latest token", async (t) => {
  const state = await worker(t, { deferPairingWrites: true });
  const pairY = new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "y".repeat(32) }, {}, resolve);
  });
  const pairZ = new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "z".repeat(32) }, {}, resolve);
  });

  for (let attempt = 0; attempt < 10 && state.pairingWrites.length === 0; attempt += 1) {
    await Promise.resolve();
  }
  assert.deepEqual(state.pairingWrites.map((write) => write.token), ["y".repeat(32)]);
  state.releasePairingWrite("y".repeat(32));
  const resultY = await pairY;
  assert.deepEqual(resultY, { ok: true });
  for (let attempt = 0; attempt < 10 && state.pairingWrites.length === 0; attempt += 1) {
    await Promise.resolve();
  }
  assert.deepEqual(state.pairingWrites.map((write) => write.token), ["z".repeat(32)]);
  state.releasePairingWrite("z".repeat(32));
  const resultZ = await pairZ;
  assert.deepEqual(resultZ, { ok: true });

  assert.equal(state.stored.pairingToken, "z".repeat(32));
  assert.equal(state.sockets.length, 2);
  state.sockets[1].open();
  assert.equal(state.sockets[1].sent[0].token, "z".repeat(32));
});

test("failed replacement reconnects using the durable token after startup read was superseded", async (t) => {
  const state = await worker(t, {
    deferFirstPairingRead: true,
    failPairingWrites: ["y".repeat(32)],
  });
  const pairY = new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "y".repeat(32) }, {}, resolve);
  });
  state.resolveFirstPairingRead();
  await Promise.resolve();
  await Promise.resolve();

  assert.deepEqual(await pairY, { ok: false, error: "storage write failed" });
  assert.equal(state.stored.pairingToken, token);
  assert.equal(state.sockets.length, 1);
  state.sockets[0].open();
  assert.equal(state.sockets[0].sent[0].token, token);
  assert.notEqual(state.status().status, "connected");
});

test("latest failed pair recovers the last successful durable token", async (t) => {
  const state = await worker(t, {
    deferPairingWrites: true,
    failPairingWrites: ["z".repeat(32)],
  });
  const pairY = new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "y".repeat(32) }, {}, resolve);
  });
  const pairZ = new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "z".repeat(32) }, {}, resolve);
  });

  for (let attempt = 0; attempt < 10 && state.pairingWrites.length === 0; attempt += 1) {
    await Promise.resolve();
  }
  state.releasePairingWrite("y".repeat(32));
  assert.deepEqual(await pairY, { ok: true });
  for (let attempt = 0; attempt < 10 && state.pairingWrites.length === 0; attempt += 1) {
    await Promise.resolve();
  }
  assert.deepEqual(await pairZ, { ok: false, error: "storage write failed" });

  assert.equal(state.stored.pairingToken, "y".repeat(32));
  assert.equal(state.sockets.length, 2);
  state.sockets[1].open();
  assert.equal(state.sockets[1].sent[0].token, "y".repeat(32));
});

test("stale failed pair cannot recover over a newer successful pair", async (t) => {
  const state = await worker(t, {
    deferPairingWrites: true,
    failPairingWrites: ["y".repeat(32)],
  });
  const pairY = new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "y".repeat(32) }, {}, resolve);
  });
  const pairZ = new Promise((resolve) => {
    state.listeners.message({ command: "pair", token: "z".repeat(32) }, {}, resolve);
  });

  for (let attempt = 0; attempt < 10 && state.pairingWrites.length === 0; attempt += 1) {
    await Promise.resolve();
  }
  assert.deepEqual(await pairY, { ok: false, error: "storage write failed" });
  for (let attempt = 0; attempt < 10 && state.pairingWrites.length === 0; attempt += 1) {
    await Promise.resolve();
  }
  state.releasePairingWrite("z".repeat(32));
  assert.deepEqual(await pairZ, { ok: true });

  assert.equal(state.stored.pairingToken, "z".repeat(32));
  state.sockets.at(-1).open();
  assert.equal(state.sockets.at(-1).sent[0].token, "z".repeat(32));
});
