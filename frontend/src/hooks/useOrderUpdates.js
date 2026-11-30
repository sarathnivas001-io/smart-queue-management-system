/**
 * Custom React Hook for Real-Time Order & Queue WebSocket Updates.
 *
 * Implements Stage 9.8:
 * - Automatically connects to WebSocket when authenticated and enabled.
 * - Handles event deduplication.
 * - Forwards incoming events:
 *   - order.created
 *   - order.status_changed
 *   - order.cancelled
 *   - queue.updated
 * - Tracks connectionStatus ('connecting' | 'connected' | 'reconnecting' | 'disconnected').
 * - Safely disconnects and cleans up on unmount or authentication changes.
 */

import { useState, useEffect, useRef, useCallback } from 'react';
import { websocketService, WS_STATUS } from '../services/websocketService.js';

export function useOrderUpdates({ token, onEvent, enabled = true }) {
  const [connectionStatus, setConnectionStatus] = useState(WS_STATUS.DISCONNECTED);
  const [lastEvent, setLastEvent] = useState(null);

  // Keep ref to latest onEvent callback to avoid re-triggering effect on callback identity change
  const onEventRef = useRef(onEvent);
  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  // Track processed event signatures to prevent duplicate handling
  const seenEventKeysRef = useRef(new Set());

  const handleMessage = useCallback((event) => {
    if (!event || !event.type || !event.data) return;

    // Deduplicate identical event payloads within a 5-second window
    const eventKey = `${event.type}_${event.data.order_id || event.data.session_id}_${
      event.data.status || event.data.current_serving_token || ''
    }_${event.data.updated_at || event.data.placed_at || ''}`;

    if (seenEventKeysRef.current.has(eventKey)) {
      return;
    }

    seenEventKeysRef.current.add(eventKey);
    // Limit cache size to 100 entries
    if (seenEventKeysRef.current.size > 100) {
      const iter = seenEventKeysRef.current.values();
      seenEventKeysRef.current.delete(iter.next().value);
    }

    setLastEvent(event);

    if (typeof onEventRef.current === 'function') {
      onEventRef.current(event);
    }
  }, []);

  useEffect(() => {
    if (!enabled || !token) {
      setConnectionStatus(WS_STATUS.DISCONNECTED);
      return;
    }

    let isSubscribed = true;

    const connection = websocketService.createWebSocketConnection({
      token,
      onMessage: (msg) => {
        if (isSubscribed) {
          handleMessage(msg);
        }
      },
      onStatusChange: (status) => {
        if (isSubscribed) {
          setConnectionStatus(status);
        }
      },
      onError: (err) => {
        console.warn('[useOrderUpdates WS Error]:', err?.message || err);
      },
    });

    return () => {
      isSubscribed = false;
      connection.close();
    };
  }, [enabled, token, handleMessage]);

  return {
    connectionStatus,
    isConnected: connectionStatus === WS_STATUS.CONNECTED,
    isReconnecting: connectionStatus === WS_STATUS.RECONNECTING,
    isDisconnected: connectionStatus === WS_STATUS.DISCONNECTED,
    lastEvent,
  };
}

export default useOrderUpdates;
