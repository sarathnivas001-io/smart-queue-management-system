/**
 * Staff Operational Context & Shared Real-Time State for SQMS.
 *
 * Implements Stage 9.9 Hardening & Gap Closure:
 * - Scoped canteen and counter assignment discovery.
 * - CASHIER role detection and permission evaluation (isCashier, canMutateOrders).
 * - Multi-counter switching with strict state isolation and in-flight request protection.
 * - Persistent WebSocket connection across counter switches and staff route navigation.
 * - Strict counter-scoped event filtering (events for other counters do not mutate active state).
 * - Automatic ticket refresh, event deduplication, and degraded REST fallback.
 */

import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import { useAuth } from './AuthContext.jsx';
import { staffService } from '../services/staffService.js';
import { websocketService, WS_STATUS } from '../services/websocketService.js';

const StaffContext = createContext(null);

export function StaffProvider({ children }) {
  const { token, user } = useAuth();

  // Assignment & Selection state
  const [canteens, setCanteens] = useState([]);
  const [selectedCanteenId, setSelectedCanteenId] = useState(() => {
    return sessionStorage.getItem('sqms_staff_canteen_id') || null;
  });
  const [counters, setCounters] = useState([]);
  const [selectedCounterId, setSelectedCounterId] = useState(() => {
    return sessionStorage.getItem('sqms_staff_counter_id') || null;
  });

  // User assignments in the currently selected canteen
  const [canteenAssignments, setCanteenAssignments] = useState([]);

  // Session & Queue state
  const [activeSession, setActiveSession] = useState(null);
  const [queueStatus, setQueueStatus] = useState(null);

  // Status & error states
  const [isLoadingContext, setIsLoadingContext] = useState(true);
  const [isLoadingSession, setIsLoadingSession] = useState(false);
  const [contextError, setContextError] = useState(null);

  // WebSocket state
  const [wsStatus, setWsStatus] = useState(WS_STATUS.DISCONNECTED);
  const [lastStaffEvent, setLastStaffEvent] = useState(null);

  // Refs for race-condition prevention and continuous socket tracking
  const selectedCanteenIdRef = useRef(selectedCanteenId);
  const selectedCounterIdRef = useRef(selectedCounterId);
  const activeSessionIdRef = useRef(null);
  const sessionRequestIdRef = useRef(0);
  const seenEventKeysRef = useRef(new Set());
  const refreshQueueAndSessionRef = useRef(null);
  const reconnectRefreshStateRef = useRef({ inFlight: false, pending: false });
  const authTokenRef = useRef(token);
  authTokenRef.current = token;

  // Keep refs synchronized
  useEffect(() => {
    selectedCanteenIdRef.current = selectedCanteenId;
  }, [selectedCanteenId]);

  useEffect(() => {
    selectedCounterIdRef.current = selectedCounterId;
  }, [selectedCounterId]);

  useEffect(() => {
    activeSessionIdRef.current = activeSession?.id || null;
  }, [activeSession]);

  // 1. Load initial assigned canteens
  const loadCanteens = useCallback(async () => {
    if (!token) return;
    setIsLoadingContext(true);
    setContextError(null);

    try {
      const assigned = await staffService.getAssignedCanteens({ token });
      setCanteens(assigned);

      if (assigned.length > 0) {
        const savedId = sessionStorage.getItem('sqms_staff_canteen_id');
        const match = assigned.find((c) => String(c.id) === String(savedId));
        const chosenId = match ? match.id : assigned[0].id;
        setSelectedCanteenId(chosenId);
        sessionStorage.setItem('sqms_staff_canteen_id', String(chosenId));
      } else {
        setSelectedCanteenId(null);
        setCounters([]);
        setSelectedCounterId(null);
      }
    } catch (err) {
      console.error('[StaffContext] Failed to load canteens:', err);
      setContextError(err.message || 'Failed to load assigned canteens.');
    } finally {
      setIsLoadingContext(false);
    }
  }, [token]);

  useEffect(() => {
    loadCanteens();
  }, [loadCanteens]);

  // 2. Load counters and user assignments when selectedCanteenId changes
  const loadCountersAndAssignments = useCallback(async () => {
    if (!token || !selectedCanteenId) {
      setCounters([]);
      setSelectedCounterId(null);
      setCanteenAssignments([]);
      return;
    }

    try {
      const [assignedCounters, assignments] = await Promise.all([
        staffService.getAssignedCounters(selectedCanteenId, { token }),
        staffService.getMyStaffAssignments(selectedCanteenId, { token }),
      ]);

      setCounters(assignedCounters);
      setCanteenAssignments(assignments);

      if (assignedCounters.length > 0) {
        const savedCounterId = sessionStorage.getItem('sqms_staff_counter_id');
        const match = assignedCounters.find((ctr) => String(ctr.id) === String(savedCounterId));
        const chosenCtrId = match ? match.id : assignedCounters[0].id;
        setSelectedCounterId(chosenCtrId);
        sessionStorage.setItem('sqms_staff_counter_id', String(chosenCtrId));
      } else {
        setSelectedCounterId(null);
        setActiveSession(null);
        setQueueStatus(null);
      }
    } catch (err) {
      console.error('[StaffContext] Failed to load counters/assignments:', err);
      setContextError(err.message || 'Failed to load assigned counters.');
    }
  }, [token, selectedCanteenId]);

  useEffect(() => {
    if (selectedCanteenId) {
      loadCountersAndAssignments();
    }
  }, [selectedCanteenId, loadCountersAndAssignments]);

  // 3. Load active session & queue status with in-flight race condition protection
  const refreshQueueAndSession = useCallback(async () => {
    if (!token || !selectedCanteenId || !selectedCounterId) {
      setActiveSession(null);
      setQueueStatus(null);
      return;
    }

    const currentReqId = ++sessionRequestIdRef.current;
    const requestToken = token;
    const targetCanteenId = selectedCanteenId;
    const targetCounterId = selectedCounterId;

    setIsLoadingSession(true);
    try {
      const [session, queue] = await Promise.all([
        staffService.getActiveSession(targetCanteenId, targetCounterId, { token }),
        staffService.getQueueStatus(targetCanteenId, targetCounterId, { token }),
      ]);

      // Guard: Discard stale response if counter/canteen switched while in flight
      if (currentReqId !== sessionRequestIdRef.current) return;
      if (authTokenRef.current !== requestToken) return;
      if (String(selectedCounterIdRef.current) !== String(targetCounterId)) return;
      if (String(selectedCanteenIdRef.current) !== String(targetCanteenId)) return;

      setActiveSession(session);
      setQueueStatus(queue);
    } catch (err) {
      if (currentReqId !== sessionRequestIdRef.current) return;
      setActiveSession(null);
      setQueueStatus(null);
    } finally {
      if (currentReqId === sessionRequestIdRef.current) {
        setIsLoadingSession(false);
      }
    }
  }, [token, selectedCanteenId, selectedCounterId]);

  refreshQueueAndSessionRef.current = refreshQueueAndSession;

  useEffect(() => {
    if (selectedCanteenId && selectedCounterId) {
      refreshQueueAndSession();
    }
  }, [selectedCanteenId, selectedCounterId, refreshQueueAndSession]);

  // 4. Canteen and Counter change handlers with immediate state clearing
  const handleSelectCanteen = useCallback((canteenId) => {
    const numId = parseInt(canteenId, 10);
    sessionRequestIdRef.current++;
    setSelectedCanteenId(numId);
    sessionStorage.setItem('sqms_staff_canteen_id', String(numId));
    sessionStorage.removeItem('sqms_staff_counter_id');
    setSelectedCounterId(null);
    setActiveSession(null);
    setQueueStatus(null);
  }, []);

  const handleSelectCounter = useCallback((counterId) => {
    const numId = parseInt(counterId, 10);
    // Invalidate any pending in-flight requests from the previous counter
    sessionRequestIdRef.current++;
    selectedCounterIdRef.current = numId;
    setSelectedCounterId(numId);
    sessionStorage.setItem('sqms_staff_counter_id', String(numId));
    // Immediately clear previous counter's session and queue to prevent stale data display
    setActiveSession(null);
    setQueueStatus(null);
  }, []);

  // 5. Persistent Real-Time WebSocket lifecycle (stays connected across counter switching)
  useEffect(() => {
    if (!token || !user) {
      setWsStatus(WS_STATUS.DISCONNECTED);
      return;
    }

    let isSubscribed = true;

    const connection = websocketService.createWebSocketConnection({
      token,
      onMessage: (msg) => {
        if (!isSubscribed || !msg || !msg.type || !msg.data) return;

        // Deduplicate events
        const eventKey = `${msg.type}_${msg.data.order_id || msg.data.session_id || ''}_${
          msg.data.status || msg.data.current_serving_token || ''
        }_${msg.data.updated_at || msg.data.placed_at || ''}`;

        if (seenEventKeysRef.current.has(eventKey)) return;

        seenEventKeysRef.current.add(eventKey);
        if (seenEventKeysRef.current.size > 100) {
          const iter = seenEventKeysRef.current.values();
          seenEventKeysRef.current.delete(iter.next().value);
        }

        const currentCounterId = selectedCounterIdRef.current;
        const currentActiveSessionId = activeSessionIdRef.current;

        // Strict counter isolation for queue.updated
        if (msg.type === 'queue.updated') {
          const { session_id, counter_id, current_serving_token, waiting_count } = msg.data;

          // If counter_id is present, it MUST match the currently selected counter
          if (counter_id && String(counter_id) !== String(currentCounterId)) {
            return;
          }

          setQueueStatus((prev) => {
            if (!prev) return prev;
            // Verify event belongs to currently active session or counter
            if (
              String(prev.session_id) === String(session_id) ||
              String(counter_id) === String(currentCounterId)
            ) {
              const nextTok =
                current_serving_token < prev.last_token_number ? current_serving_token + 1 : null;
              return {
                ...prev,
                current_serving_token,
                waiting_count,
                next_token_number: nextTok,
              };
            }
            return prev;
          });
        }

        // Strict counter isolation for order.created
        if (msg.type === 'order.created') {
          const { session_id, counter_id, token_number } = msg.data;

          if (counter_id && String(counter_id) !== String(currentCounterId)) {
            return;
          }

          setQueueStatus((prev) => {
            if (!prev) return prev;
            if (
              String(prev.session_id) === String(session_id) ||
              String(counter_id) === String(currentCounterId)
            ) {
              const maxToken = Math.max(prev.last_token_number, token_number || 0);
              const nextTok =
                prev.current_serving_token < maxToken ? prev.current_serving_token + 1 : null;
              return {
                ...prev,
                last_token_number: maxToken,
                waiting_count: prev.waiting_count + 1,
                next_token_number: nextTok,
              };
            }
            return prev;
          });
        }

        // Emit lastStaffEvent with counter context
        setLastStaffEvent({
          type: msg.type,
          data: msg.data,
          receivedAt: Date.now(),
        });
      },
      onStatusChange: (status) => {
        if (isSubscribed) {
          setWsStatus(status);
        }
      },
      onConnected: ({ reconnected } = {}) => {
        if (!isSubscribed || !reconnected) return;
        const state = reconnectRefreshStateRef.current;
        if (state.inFlight) {
          state.pending = true;
          return;
        }

        state.inFlight = true;
        void (async () => {
          try {
            do {
              state.pending = false;
              if (!isSubscribed) break;
              await refreshQueueAndSessionRef.current?.();
            } while (state.pending && isSubscribed);
          } catch (err) {
            if (isSubscribed && err?.name !== 'AbortError') {
              console.warn('[StaffContext] Reconnect reconciliation failed:', err?.message || err);
            }
          } finally {
            state.inFlight = false;
            state.pending = false;
          }
        })();
      },
      onError: (err) => {
        console.warn('[StaffContext WS Error]:', err?.message || err);
      },
    });

    return () => {
      isSubscribed = false;
      connection.close();
    };
  }, [token, user]); // Stays connected continuously across counter switching!

  // Derive active counter assignment and operational role
  const selectedCanteen = canteens.find((c) => String(c.id) === String(selectedCanteenId)) || null;
  const selectedCounter = counters.find((ctr) => String(ctr.id) === String(selectedCounterId)) || null;

  // Resolve matching assignment for the selected counter (or canteen-wide assignment)
  const currentAssignment =
    canteenAssignments.find((a) => String(a.counter_id) === String(selectedCounterId)) ||
    canteenAssignments.find((a) => a.counter_id === null) ||
    null;

  const currentStaffRole = currentAssignment?.staff_role || null;

  // Role permissions
  const isSuperAdmin = user?.role === 'SUPER_ADMIN';
  const isCanteenAdmin = user?.role === 'CANTEEN_ADMIN';
  const isStaffRole = user?.role === 'STAFF';

  // CASHIER check: STAFF user assigned with CASHIER operational role
  const isCashier = Boolean(isStaffRole && currentStaffRole === 'CASHIER');

  // Operational mutation permissions (Serve Next and Order Status Updates)
  const canMutateOrders = Boolean(
    isSuperAdmin ||
      (isCanteenAdmin && currentStaffRole === 'MANAGER') ||
      (isStaffRole && (currentStaffRole === 'OPERATOR' || currentStaffRole === 'MANAGER'))
  );

  const value = {
    canteens,
    selectedCanteen,
    selectedCanteenId,
    selectCanteen: handleSelectCanteen,
    counters,
    selectedCounter,
    selectedCounterId,
    selectCounter: handleSelectCounter,
    activeSession,
    queueStatus,
    setQueueStatus,
    isLoadingContext,
    isLoadingSession,
    contextError,
    refreshQueueAndSession,
    wsStatus,
    isConnected: wsStatus === WS_STATUS.CONNECTED,
    isReconnecting: wsStatus === WS_STATUS.RECONNECTING,
    isDisconnected: wsStatus === WS_STATUS.DISCONNECTED,
    lastStaffEvent,
    currentStaffRole,
    isCashier,
    canMutateOrders,
  };

  return <StaffContext.Provider value={value}>{children}</StaffContext.Provider>;
}

export function useStaff() {
  const context = useContext(StaffContext);
  if (!context) {
    throw new Error('useStaff must be used within a StaffProvider.');
  }
  return context;
}

export default StaffContext;
