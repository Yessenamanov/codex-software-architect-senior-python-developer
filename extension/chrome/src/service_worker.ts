import { ChromeTabCollector } from "./browser_collector.js";
import {
  isIncompatibleHandshakeClose,
  isIncompatibleServerProtocol,
  shouldReuseCollectorSocket,
} from "./connection_policy.js";
import {
  buildHello,
  CLIENT_VERSION,
  parseServerMessage,
  PROTOCOL_VERSION,
  SERVER_URL,
  type ServerMessage,
} from "./protocol.js";
import { CollectorRunController } from "./run_controller.js";
import { WebSocketRunTransport } from "./run_transport.js";
import { runStatusText } from "./popup_copy.js";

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
let pairingGeneration = 0;
let pendingPairingWrites = 0;
let pairingWriteQueue: Promise<void> = Promise.resolve();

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
          : `${detail}. ${runStatusText(runStatus)}`,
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
  if (incompatibleBuild || pendingPairingWrites > 0) return;
  const generation = pairingGeneration;
  const stored = await chrome.storage.local.get([TOKEN_KEY]);
  if (generation !== pairingGeneration || pendingPairingWrites > 0) return;
  const token = stored[TOKEN_KEY];
  if (typeof token !== "string" || token.length < 32) {
    setStatus("unpaired", "Введите код сопряжения из Cookie Fresh");
    return;
  }
  connect(token);
}

async function saveTokenAndConnect(token: string): Promise<void> {
  if (incompatibleBuild) {
    throw new Error("Версия расширения устарела. Обновите расширение из Cookie Fresh.");
  }
  if (token.length < 32) {
    throw new Error("Код сопряжения слишком короткий");
  }
  const generation = ++pairingGeneration;
  pendingPairingWrites += 1;
  let writeFailed = false;
  let writeError: unknown;
  try {
    await persistPairingToken(token);
  } catch (error) {
    writeFailed = true;
    writeError = error;
  } finally {
    pendingPairingWrites -= 1;
  }
  if (writeFailed) {
    if (generation === pairingGeneration) {
      reconnectAttempt = 0;
      await connectIfPaired();
    }
    throw writeError;
  }
  if (generation !== pairingGeneration) return;
  reconnectAttempt = 0;
  connect(token);
}

function persistPairingToken(token: string): Promise<void> {
  const write = pairingWriteQueue.then(() => chrome.storage.local.set({ [TOKEN_KEY]: token }));
  pairingWriteQueue = write.catch(() => {});
  return write;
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
  setStatus("connecting", "Подключение к Cookie Fresh…");
  const candidate = new WebSocket(SERVER_URL);
  socket = candidate;
  socketToken = token;
  const transport = new WebSocketRunTransport((payload) => {
    if (candidate.readyState !== WebSocket.OPEN || socket !== candidate) {
      throw new Error("Соединение с Cookie Fresh закрыто");
    }
    candidate.send(payload);
  });
  const controller = new CollectorRunController(new ChromeTabCollector(), transport);
  runTransport = transport;
  runController = controller;
  const helloRequestId = crypto.randomUUID();
  let authenticated = false;

  candidate.addEventListener("open", () => {
    if (socket !== candidate) return;
    candidate.send(
      JSON.stringify(buildHello(chrome.runtime.id, CLIENT_VERSION, token, helloRequestId)),
    );
  });
  candidate.addEventListener("message", (event: MessageEvent<unknown>) => {
    if (socket !== candidate) return;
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
        setStatus("connected", `Подключено к Cookie Fresh ${message.server_version}`);
        startKeepalive(candidate);
        return;
      }
      if (!authenticated) {
        throw new Error("Cookie Fresh прислал команду до подключения");
      }
      handleCollectorMessage(message, controller, transport);
    } catch {
      if (socket === candidate) {
        if (!authenticated && isIncompatibleServerProtocol(event.data)) {
          incompatibleBuild = true;
          void chrome.alarms.clear(RECONNECT_ALARM);
        }
        setStatus("error", incompatibleBuild
          ? "Версия расширения устарела. Обновите расширение из Cookie Fresh."
          : "Cookie Fresh прислал несовместимый ответ");
      }
      candidate.close(1002, "invalid server message");
    }
  });
  candidate.addEventListener("close", (event: CloseEvent) => {
    transport.rejectAll("Соединение с Cookie Fresh закрыто");
    const activeRunId = controller.status.runId;
    if (activeRunId !== null) {
      void controller.cancel(activeRunId);
    }
    if (socket === candidate) {
      if (!authenticated && isIncompatibleHandshakeClose(event.code, event.reason)) {
        incompatibleBuild = true;
        void chrome.alarms.clear(RECONNECT_ALARM);
        setStatus("error", "Версия расширения устарела. Обновите расширение из Cookie Fresh.");
      }
      socket = undefined;
      socketToken = undefined;
      clearKeepalive();
      if (status !== "error") {
        setStatus("disconnected", "Cookie Fresh недоступен или отклонил подключение");
      }
      if (runTransport === transport) {
        runTransport = undefined;
      }
      if (runController === controller) {
        runController = undefined;
      }
      if (!incompatibleBuild && (event.code !== 1008 || authenticated)) {
        scheduleReconnect();
      }
    }
  });
  candidate.addEventListener("error", () => {
    if (socket === candidate) {
      setStatus("error", "Не удалось подключиться к Cookie Fresh");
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
      transport.rejectAll("Сбор отменён");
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
