import { ChromeTabCollector } from "./browser_collector.js";
import { isIncompatibleHandshakeClose, shouldReuseCollectorSocket } from "./connection_policy.js";
import {
  buildHello,
  parseServerMessage,
  PROTOCOL_VERSION,
  SERVER_URL,
  type ServerMessage,
} from "./protocol.js";
import { CollectorRunController } from "./run_controller.js";
import { WebSocketRunTransport } from "./run_transport.js";

const CLIENT_VERSION = "0.2.1";
const TOKEN_KEY = "pairingToken";
const KEEPALIVE_MILLISECONDS = 20_000;
const RECONNECT_ALARM = "collector-reconnect";

type PublicStatus = "unpaired" | "connecting" | "connected" | "disconnected" | "error";

let socket: WebSocket | undefined;
let socketToken: string | undefined;
let runController: CollectorRunController | undefined;
let runTransport: WebSocketRunTransport | undefined;
let keepaliveTimer: ReturnType<typeof setInterval> | undefined;
let status: PublicStatus = "unpaired";
let detail = "Код сопряжения не настроен";
let reconnectAttempt = 0;
let incompatibleBuild = false;

chrome.runtime.onInstalled.addListener(() => {
  void connectIfPaired();
});
chrome.runtime.onStartup.addListener(() => {
  void connectIfPaired();
});
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === RECONNECT_ALARM) {
    void connectIfPaired();
  }
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (isCommand(message, "collector_status")) {
    const runStatus = runController?.status;
    sendResponse({
      status,
      detail:
        runStatus === undefined || runStatus.phase === "idle"
          ? detail
          : `${detail}. ${runStatus.detail}`,
      extensionId: chrome.runtime.id,
    });
    return;
  }
  if (isPairCommand(message)) {
    void saveTokenAndConnect(message.token).then(
      () => sendResponse({ ok: true }),
      (error: unknown) =>
        sendResponse({ ok: false, error: error instanceof Error ? error.message : "Ошибка" }),
    );
    return true;
  }
});

void connectIfPaired();

async function connectIfPaired(): Promise<void> {
  if (incompatibleBuild) return;
  const stored = await chrome.storage.local.get([TOKEN_KEY]);
  const token = stored[TOKEN_KEY];
  if (typeof token !== "string" || token.length < 32) {
    setStatus("unpaired", "Введите код сопряжения из AI Laptop Hunter");
    return;
  }
  connect(token);
}

async function saveTokenAndConnect(token: string): Promise<void> {
  if (incompatibleBuild) {
    throw new Error("Collector extension is incompatible; reload/update the packaged extension.");
  }
  if (token.length < 32) {
    throw new Error("Код сопряжения слишком короткий");
  }
  await chrome.storage.local.set({ [TOKEN_KEY]: token });
  reconnectAttempt = 0;
  connect(token);
}

function connect(token: string): void {
  if (incompatibleBuild) return;
  if (shouldReuseCollectorSocket(socketToken, token, socket?.readyState)) {
    return;
  }

  const previous = socket;
  if (
    previous !== undefined &&
    (previous.readyState === WebSocket.CONNECTING || previous.readyState === WebSocket.OPEN)
  ) {
    previous.close(1000, "pairing changed");
  }
  clearKeepalive();
  setStatus("connecting", "Подключение к AI Laptop Hunter…");
  const candidate = new WebSocket(SERVER_URL);
  socket = candidate;
  socketToken = token;
  const transport = new WebSocketRunTransport((payload) => {
    if (candidate.readyState !== WebSocket.OPEN || socket !== candidate) {
      throw new Error("Hunter connection is closed");
    }
    candidate.send(payload);
  });
  const controller = new CollectorRunController(new ChromeTabCollector(), transport);
  runTransport = transport;
  runController = controller;
  const helloRequestId = crypto.randomUUID();
  let authenticated = false;

  candidate.addEventListener("open", () => {
    candidate.send(
      JSON.stringify(buildHello(chrome.runtime.id, CLIENT_VERSION, token, helloRequestId)),
    );
  });
  candidate.addEventListener("message", (event: MessageEvent<unknown>) => {
    if (typeof event.data !== "string") {
      candidate.close(1003, "text messages required");
      return;
    }
    try {
      const message = parseServerMessage(event.data);
      if (message.type === "hello_ack" && message.request_id === helloRequestId) {
        authenticated = true;
        reconnectAttempt = 0;
        void chrome.alarms.clear(RECONNECT_ALARM);
        setStatus("connected", `Подключено к Hunter ${message.server_version}`);
        startKeepalive(candidate);
        return;
      }
      if (!authenticated) {
        throw new Error("Hunter sent a command before authentication");
      }
      handleCollectorMessage(message, controller, transport);
    } catch {
      if (socket === candidate) {
        if (!authenticated) {
          incompatibleBuild = true;
          void chrome.alarms.clear(RECONNECT_ALARM);
        }
        setStatus("error", !authenticated
          ? "Collector extension is incompatible; reload/update the packaged extension."
          : "Hunter прислал несовместимый ответ");
      }
      candidate.close(1002, "invalid server message");
    }
  });
  candidate.addEventListener("close", (event: CloseEvent) => {
    transport.rejectAll("Hunter connection closed");
    const activeRunId = controller.status.runId;
    if (activeRunId !== null) {
      void controller.cancel(activeRunId);
    }
    if (socket === candidate) {
      if (!authenticated && isIncompatibleHandshakeClose(event.code, event.reason)) {
        incompatibleBuild = true;
        void chrome.alarms.clear(RECONNECT_ALARM);
        setStatus("error", "Collector extension is incompatible; reload/update the packaged extension.");
      }
      socket = undefined;
      socketToken = undefined;
      clearKeepalive();
      if (status !== "error") {
        setStatus("disconnected", "Hunter недоступен или отклонил подключение");
      }
      if (runTransport === transport) {
        runTransport = undefined;
      }
      if (runController === controller) {
        runController = undefined;
      }
      if (!incompatibleBuild && event.code !== 1002 && (event.code !== 1008 || authenticated)) {
        scheduleReconnect();
      }
    }
  });
  candidate.addEventListener("error", () => {
    if (socket === candidate) {
      setStatus("error", "Не удалось подключиться к локальному Hunter");
    }
  });
}

function scheduleReconnect(): void {
  reconnectAttempt += 1;
  const delaySeconds = Math.min(60, 5 * 2 ** Math.min(reconnectAttempt - 1, 4));
  chrome.alarms.create(RECONNECT_ALARM, { delayInMinutes: delaySeconds / 60 });
}

function handleCollectorMessage(
  message: ServerMessage,
  controller: CollectorRunController,
  transport: WebSocketRunTransport,
): void {
  if (transport.accept(message)) {
    return;
  }
  if (message.type === "run_requested") {
    void controller.start(message);
    return;
  }
  if (message.type === "cancel_run") {
    void controller.cancel(message.run_id).then(() => {
      transport.rejectAll("Collection run cancelled");
    });
  }
}

function startKeepalive(connection: WebSocket): void {
  clearKeepalive();
  keepaliveTimer = setInterval(() => {
    if (connection.readyState !== WebSocket.OPEN) {
      return;
    }
    connection.send(
      JSON.stringify({
        type: "ping",
        protocol_version: PROTOCOL_VERSION,
        request_id: crypto.randomUUID(),
      }),
    );
  }, KEEPALIVE_MILLISECONDS);
}

function clearKeepalive(): void {
  if (keepaliveTimer !== undefined) {
    clearInterval(keepaliveTimer);
    keepaliveTimer = undefined;
  }
}

function setStatus(next: PublicStatus, nextDetail: string): void {
  status = next;
  detail = nextDetail;
}

function isCommand(value: unknown, command: string): value is Record<string, string> {
  return typeof value === "object" && value !== null && Reflect.get(value, "command") === command;
}

function isPairCommand(value: unknown): value is { command: "pair"; token: string } {
  return isCommand(value, "pair") && typeof Reflect.get(value, "token") === "string";
}
