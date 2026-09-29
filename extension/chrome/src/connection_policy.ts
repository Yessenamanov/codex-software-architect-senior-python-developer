export const SOCKET_CONNECTING = 0;
export const SOCKET_OPEN = 1;

export function isIncompatibleHandshakeClose(code: number, reason: string): boolean {
  return code === 1008 &&
    (reason === "incompatible collector extension" || reason === "invalid collector message");
}

/**
 * Reuse an in-flight or authenticated socket for the same persisted pairing token.
 *
 * MV3 can invoke connection entry points concurrently (module load, onStartup,
 * onInstalled, reconnect alarm). Closing a CONNECTING socket just to create the
 * same connection again races the WebSocket handshake and can make Chrome report
 * that the socket was closed before the connection was established.
 */
export function shouldReuseCollectorSocket(
  activeToken: string | undefined,
  requestedToken: string,
  readyState: number | undefined,
): boolean {
  return (
    activeToken === requestedToken &&
    (readyState === SOCKET_CONNECTING || readyState === SOCKET_OPEN)
  );
}
