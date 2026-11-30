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
 * @param {Function} [options.onError] - Optional error handler (err) => void
 * @param {number} [options.maxReconnectAttempts=5]
 * @returns {{ close: () => void, send: (payload: any) => void }}
 */
export function createWebSocketConnection({
  token,
  onMessage,
  onStatusChange,
  onError,
  maxReconnectAttempts = 6,
}) {
  let ws = null;
  let isManuallyClosed = false;
  let pingIntervalId = null;
  let reconnectTimeoutId = null;
  let reconnectAttempts = 0;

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

    try {
      // 1. Obtain fresh single-use ticket using REST API
      const ticketRes = await orderService.getWebSocketTicket({ token });
      if (!ticketRes || !ticketRes.ticket) {
        throw new Error('Failed to acquire valid WebSocket ticket.');
      }

      const ticket = ticketRes.ticket;

      // 2. Build WebSocket URL
      const wsUrl = `${config.wsBaseUrl}?ticket=${encodeURIComponent(ticket)}`;

      // 3. Instantiate native WebSocket
      ws = new WebSocket(wsUrl);

      ws.onopen = () => {
        if (isManuallyClosed) {
          ws.close();
          return;
        }
        reconnectAttempts = 0;
        setStatus(WS_STATUS.CONNECTED);
        startHeartbeat(ws);
      };

      ws.onmessage = (event) => {
        try {
          const parsed = JSON.parse(event.data);
          if (!parsed || typeof parsed !== 'object') return;

          // Internal control messages
          if (parsed.type === 'connected') {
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

      ws.onerror = (err) => {
        if (typeof onError === 'function') {
          onError(err);
        }
      };

      ws.onclose = (event) => {
        cleanupTimers();

        // 1008 indicates policy violation (e.g. invalid/expired/already consumed ticket or inactive user)
        if (event.code === 1008) {
          console.warn('[WS Policy Violation] Rejected with code 1008:', event.reason);
        }

        if (!isManuallyClosed) {
          scheduleReconnect();
        } else {
          setStatus(WS_STATUS.DISCONNECTED);
        }
      };
    } catch (err) {
      if (!isManuallyClosed) {
        if (typeof onError === 'function') {
          onError(err);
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
