import { buildHello, parseServerMessage, PROTOCOL_VERSION, SERVER_URL } from "./protocol.js";

const CLIENT_VERSION = "0.1.0";
const TOKEN_KEY = "pairingToken";
const KEEPALIVE_MILLISECONDS = 20_000;

type PublicStatus = "unpaired" | "connecting" | "connected" | "disconnected" | "error";

let socket: WebSocket | undefined;
let keepaliveTimer: ReturnType<typeof setInterval> | undefined;
let status: PublicStatus = "unpaired";
let detail = "Код сопряжения не настроен";

chrome.runtime.onInstalled.addListener(() => {
  void connectIfPaired();
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (isCommand(message, "collector_status")) {
    sendResponse({ status, detail, extensionId: chrome.runtime.id });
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
  const stored = await chrome.storage.local.get([TOKEN_KEY]);
  const token = stored[TOKEN_KEY];
  if (typeof token !== "string" || token.length < 32) {
    setStatus("unpaired", "Введите код сопряжения из AI Laptop Hunter");
    return;
  }
  connect(token);
}

async function saveTokenAndConnect(token: string): Promise<void> {
  if (token.length < 32) {
    throw new Error("Код сопряжения слишком короткий");
  }
  await chrome.storage.local.set({ [TOKEN_KEY]: token });
  connect(token);
}

function connect(token: string): void {
  socket?.close();
  clearKeepalive();
  setStatus("connecting", "Подключение к AI Laptop Hunter…");
  const candidate = new WebSocket(SERVER_URL);
  socket = candidate;
  const helloRequestId = crypto.randomUUID();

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
        setStatus("connected", `Подключено к Hunter ${message.server_version}`);
        startKeepalive(candidate);
      }
    } catch {
      setStatus("error", "Hunter прислал несовместимый ответ");
      candidate.close(1002, "invalid server message");
    }
  });
  candidate.addEventListener("close", () => {
    clearKeepalive();
    if (socket === candidate && status !== "error") {
      setStatus("disconnected", "Hunter недоступен или отклонил подключение");
    }
  });
  candidate.addEventListener("error", () => {
    setStatus("error", "Не удалось подключиться к локальному Hunter");
  });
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
  return (
    isCommand(value, "pair") &&
    typeof Reflect.get(value, "token") === "string"
  );
}
