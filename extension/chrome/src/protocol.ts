export const PROTOCOL_VERSION = "1.0" as const;
export const SERVER_URL = "ws://127.0.0.1:17654" as const;

export interface HelloMessage {
  type: "hello";
  protocol_version: typeof PROTOCOL_VERSION;
  request_id: string;
  extension_id: string;
  client_version: string;
  token: string;
}

export interface PingMessage {
  type: "ping";
  protocol_version: typeof PROTOCOL_VERSION;
  request_id: string;
}

export interface HelloAckMessage {
  type: "hello_ack";
  protocol_version: typeof PROTOCOL_VERSION;
  request_id: string;
  server_version: string;
}

export interface PongMessage {
  type: "pong";
  protocol_version: typeof PROTOCOL_VERSION;
  request_id: string;
}

export type ServerMessage = HelloAckMessage | PongMessage;

export function buildHello(
  extensionId: string,
  clientVersion: string,
  token: string,
  requestId = crypto.randomUUID(),
): HelloMessage {
  if (!/^[a-p]{32}$/.test(extensionId)) {
    throw new Error("Invalid Chrome extension ID");
  }
  if (token.length < 32) {
    throw new Error("Pairing token is too short");
  }
  return {
    type: "hello",
    protocol_version: PROTOCOL_VERSION,
    request_id: requestId,
    extension_id: extensionId,
    client_version: clientVersion,
    token,
  };
}

export function parseServerMessage(raw: string): ServerMessage {
  const value: unknown = JSON.parse(raw);
  if (!isRecord(value) || value.protocol_version !== PROTOCOL_VERSION) {
    throw new Error("Incompatible collector protocol");
  }
  if (typeof value.request_id !== "string" || value.request_id.length === 0) {
    throw new Error("Invalid collector request ID");
  }
  if (value.type === "hello_ack" && typeof value.server_version === "string") {
    return value as unknown as HelloAckMessage;
  }
  if (value.type === "pong") {
    return value as unknown as PongMessage;
  }
  throw new Error("Unknown collector server message");
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
