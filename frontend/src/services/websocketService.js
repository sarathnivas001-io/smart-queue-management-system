/**
 * WebSocket Client Service for SQMS.
 *
 * Implements Stage 9.8 Real-Time Updates:
 * - Obtains short-lived (60s) single-use tickets from POST /api/v1/ws/ticket.
 * - Establishes WebSocket connection via ws://.../ws?ticket=<ticket>.
 * - Periodically sends {"type": "ping"} to keep connection active and tests {"type": "pong"}.
 * - Emits parsed business events:
 *   - order.created
 *   - order.status_changed
 *   - order.cancelled
 *   - queue.updated
 * - Handles connection states: 'connecting', 'connected', 'reconnecting', 'disconnected'.
 * - Implements graceful exponential backoff reconnection with fresh ticket acquisition.
 * - Never transmits raw JWTs in the WebSocket query parameter.
 */

import { config } from './config.js';
import { orderService } from './orderService.js';

export const WS_STATUS = {
  CONNECTING: 'connecting',
  CONNECTED: 'connected',
  RECONNECTING: 'reconnecting',
  DISCONNECTED: 'disconnected',
};

/**
 * Creates and manages a resilient WebSocket connection with automatic
 * single-use ticket refresh and reconnection backoff.
 *
 * @param {Object} options
 * @param {string} options.token - Bearer access token for ticket issuance
 * @param {Function} options.onMessage - Callback for parsed business events (msg) => void
 * @param {Function} [options.onStatusChange] - Callback for connection status (status) => void
 * @param {Function} [options.onConnected] - Called after the authenticated connected acknowledgement
 * @param {Function} [options.onError] - Optional error handler (err) => void
 * @param {number} [options.maxReconnectAttempts=5]
 * @returns {{ close: () => void, send: (payload: any) => void }}
 */
export function createWebSocketConnection({
  token,
  onMessage,
  onStatusChange,
  onConnected,
  onError,
  maxReconnectAttempts = 6,
}) {
  let ws = null;
  let isManuallyClosed = false;
  let pingIntervalId = null;
  let reconnectTimeoutId = null;
  let reconnectAttempts = 0;
  let hasAuthenticatedConnection = false;

  const setStatus = (newStatus) => {
    if (typeof onStatusChange === 'function') {
      onStatusChange(newStatus);
    }
  };

  const cleanupTimers = () => {
    if (pingIntervalId) {
      clearInterval(pingIntervalId);
      pingIntervalId = null;
    }
    if (reconnectTimeoutId) {
      clearTimeout(reconnectTimeoutId);
      reconnectTimeoutId = null;
    }
  };

  const startHeartbeat = (socket) => {
    cleanupTimers();
    // Send ping every 25 seconds
    pingIntervalId = setInterval(() => {
      if (socket && socket.readyState === WebSocket.OPEN) {
        try {
          socket.send(JSON.stringify({ type: 'ping' }));
        } catch {
          // Send failure will trigger onclose
        }
      }
    }, 25000);
  };

  const scheduleReconnect = () => {
    if (isManuallyClosed) return;

    if (reconnectAttempts >= maxReconnectAttempts) {
      setStatus(WS_STATUS.DISCONNECTED);
      if (typeof onError === 'function') {
        onError(new Error('WebSocket maximum reconnection attempts exceeded.'));
      }
      return;
    }

    setStatus(WS_STATUS.RECONNECTING);
    reconnectAttempts++;

    // Exponential backoff: 1.5s, 3s, 6s, capped at 10s
    const backoffMs = Math.min(10000, Math.floor(1500 * Math.pow(1.6, reconnectAttempts - 1)));

    reconnectTimeoutId = setTimeout(() => {
      connect();
    }, backoffMs);
  };

  async function connect() {
    if (isManuallyClosed) return;

    setStatus(reconnectAttempts > 0 ? WS_STATUS.RECONNECTING : WS_STATUS.CONNECTING);
    let failureMessage = 'Unable to obtain a fresh WebSocket ticket.';

    try {
      // 1. Obtain fresh single-use ticket using REST API
      const ticketRes = await orderService.getWebSocketTicket({ token });
      if (!ticketRes || !ticketRes.ticket) {
        throw new Error('Failed to acquire valid WebSocket ticket.');
      }

      if (isManuallyClosed) return;

      const ticket = ticketRes.ticket;

      // 2. Build WebSocket URL
      const wsUrl = `${config.wsBaseUrl}?ticket=${encodeURIComponent(ticket)}`;

      // 3. Instantiate native WebSocket
      failureMessage = 'Unable to establish the WebSocket connection.';
      const socket = new WebSocket(wsUrl);
      ws = socket;

      socket.onopen = () => {
        if (isManuallyClosed) {
          socket.close();
          return;
        }
      };

      let acknowledged = false;
      socket.onmessage = (event) => {
        try {
          const parsed = JSON.parse(event.data);
          if (!parsed || typeof parsed !== 'object') return;

          // Internal control messages
          if (parsed.type === 'connected') {
            if (acknowledged || isManuallyClosed || ws !== socket) return;
            acknowledged = true;
            const reconnected = hasAuthenticatedConnection || reconnectAttempts > 0;
            hasAuthenticatedConnection = true;
            reconnectAttempts = 0;
            setStatus(WS_STATUS.CONNECTED);
            startHeartbeat(socket);
            if (typeof onConnected === 'function') {
              try {
                onConnected({ reconnected });
              } catch {
                if (typeof onError === 'function') {
                  onError(new Error('WebSocket reconnect reconciliation could not start.'));
                }
              }
            }
            return;
          }
          if (parsed.type === 'pong') {
            return;
          }
          if (parsed.type === 'error') {
            return;
          }

          // Dispatch business events to callback
          if (typeof onMessage === 'function') {
            onMessage(parsed);
          }
        } catch (err) {
          console.warn('[WS Parse Error] Unable to parse WebSocket message:', err);
        }
      };

      socket.onerror = (err) => {
        if (typeof onError === 'function') {
          // Browser error objects may include the connection URL. Never forward
          // transport diagnostics that could contain the single-use ticket.
          onError(new Error('WebSocket transport error.'));
        }
      };

      socket.onclose = (event) => {
        if (ws === socket) {
          cleanupTimers();
          ws = null;
        }

        // 1008 indicates policy violation (e.g. invalid/expired/already consumed ticket or inactive user)
        if (event.code === 1008) {
          console.warn('[WS Policy Violation] Connection rejected with close code 1008.');
        }

        if (!isManuallyClosed && !ws) {
          scheduleReconnect();
        } else {
          setStatus(WS_STATUS.DISCONNECTED);
        }
      };
    } catch {
      if (!isManuallyClosed) {
        if (typeof onError === 'function') {
          onError(new Error(failureMessage));
        }
        scheduleReconnect();
      } else {
        setStatus(WS_STATUS.DISCONNECTED);
      }
    }
  }

  // Initial connect invocation
  connect();

  return {
    close: () => {
      isManuallyClosed = true;
      cleanupTimers();
      if (ws) {
        try {
          ws.close(1000, 'Client unmounted');
        } catch {
          // Ignore close errors
        }
        ws = null;
      }
      setStatus(WS_STATUS.DISCONNECTED);
    },
    send: (payload) => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        const text = typeof payload === 'string' ? payload : JSON.stringify(payload);
        ws.send(text);
      }
    },
  };
}

export const websocketService = {
  WS_STATUS,
  createWebSocketConnection,
};

export default websocketService;
