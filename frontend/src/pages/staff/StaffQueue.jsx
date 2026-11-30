/**
 * Staff Live Queue Dashboard Component for SQMS.
 *
 * Implements Stage 9.9 Phase 2 & Gap Closure:
 * - Scoped canteen and counter context presentation
 * - Counter selector populated strictly from backend assignments
 * - Active service session and authoritative queue metrics
 * - CASHIER read-only view enforcement (Serve Next hidden for Cashier role)
 * - Multi-counter switching with strict state isolation and in-flight request protection
 * - Prominent "Serve Next" operation with optimistic concurrency (expected_current_token)
 * - Counter-isolated real-time WebSocket event binding and manual refresh
 */

import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useStaff } from '../../context/StaffContext.jsx';
import { staffService } from '../../services/staffService.js';

export default function StaffQueue() {
  const { token } = useAuth();
  const {
    canteens,
    selectedCanteen,
    selectedCanteenId,
    selectCanteen,
    counters,
    selectedCounter,
    selectedCounterId,
    selectCounter,
    activeSession,
    queueStatus,
    setQueueStatus,
    isLoadingContext,
    isLoadingSession,
    contextError,
    refreshQueueAndSession,
    wsStatus,
    isConnected,
    isReconnecting,
    lastStaffEvent,
    currentStaffRole,
    isCashier,
    canMutateOrders,
  } = useStaff();

  // Local state for queue orders and actions
  const [sessionOrders, setSessionOrders] = useState([]);
  const [isLoadingOrders, setIsLoadingOrders] = useState(false);
  const [isServingNext, setIsServingNext] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [actionSuccess, setActionSuccess] = useState(null);

  // In-flight request tracking for counter switching race-condition prevention
  const ordersReqIdRef = useRef(0);

  // Immediately clear previous counter's orders when counter changes
  useEffect(() => {
    ordersReqIdRef.current++;
    setSessionOrders([]);
    setActionError(null);
    setActionSuccess(null);
  }, [selectedCounterId]);

  // Fetch recent active orders for the current session
  const fetchSessionOrders = useCallback(async () => {
    if (!token || !selectedCanteenId || !selectedCounterId || !activeSession) {
      setSessionOrders([]);
      return;
    }

    const currentReqId = ++ordersReqIdRef.current;
    const targetCanteenId = selectedCanteenId;
    const targetCounterId = selectedCounterId;
    const targetSessionId = activeSession.id;

    setIsLoadingOrders(true);
    try {
      const response = await staffService.listSessionOrders({
        canteenId: targetCanteenId,
        counterId: targetCounterId,
        sessionId: targetSessionId,
        size: 20,
        token,
      });

      // Discard response if counter or session changed while in flight
      if (currentReqId !== ordersReqIdRef.current) return;
      if (String(selectedCounterId) !== String(targetCounterId)) return;
      if (String(activeSession?.id) !== String(targetSessionId)) return;

      setSessionOrders(response.items || []);
    } catch (err) {
      if (currentReqId !== ordersReqIdRef.current) return;
      console.warn('[StaffQueue] Failed to fetch session orders:', err);
    } finally {
      if (currentReqId === ordersReqIdRef.current) {
        setIsLoadingOrders(false);
      }
    }
  }, [token, selectedCanteenId, selectedCounterId, activeSession]);

  useEffect(() => {
    fetchSessionOrders();
  }, [fetchSessionOrders]);

  // React to incoming WebSocket events with strict counter isolation
  useEffect(() => {
    if (!lastStaffEvent) return;

    const { type, data } = lastStaffEvent;

    // Strict counter isolation: ignore event if counter_id is present and does not match
    if (data.counter_id && String(data.counter_id) !== String(selectedCounterId)) {
      return;
    }

    if (activeSession && String(data.session_id) === String(activeSession.id)) {
      if (type === 'order.created' || type === 'order.status_changed' || type === 'order.cancelled') {
        fetchSessionOrders();
      }
    }
  }, [lastStaffEvent, activeSession, selectedCounterId, fetchSessionOrders]);

  // Handle Serve Next operation
  const handleServeNext = async () => {
    if (!activeSession || !queueStatus || isServingNext || !canMutateOrders) return;

    setIsServingNext(true);
    setActionError(null);
    setActionSuccess(null);

    try {
      const updatedQueue = await staffService.serveNext({
        canteenId: selectedCanteenId,
        counterId: selectedCounterId,
        sessionId: activeSession.id,
        expectedCurrentToken: queueStatus.current_serving_token,
        token,
      });

      // Update authoritative queue state directly
      setQueueStatus(updatedQueue);
      setActionSuccess(`Serving Token #${updatedQueue.current_serving_token} called at counter!`);

      // Refresh orders list
      fetchSessionOrders();
    } catch (err) {
      console.error('[StaffQueue] Serve next failed:', err);
      setActionError(err.message || 'Failed to advance serving token.');
      // On conflict or stale error, immediately reconcile authoritative queue status
      refreshQueueAndSession();
      fetchSessionOrders();
    } finally {
      setIsServingNext(false);
    }
  };

  // Derive readiness
  const isSessionActive = Boolean(activeSession && activeSession.status === 'ACTIVE');
  const hasTokensToServe = Boolean(
    queueStatus &&
      queueStatus.waiting_count > 0 &&
      queueStatus.current_serving_token < queueStatus.last_token_number
  );
  const isServeNextDisabled = !isSessionActive || !hasTokensToServe || isServingNext || !canMutateOrders;

  // Active queue count breakdown
  const inPrepCount = sessionOrders.filter((o) => o.status === 'IN_PREPARATION').length;
  const readyCount = sessionOrders.filter((o) => o.status === 'READY_FOR_PICKUP').length;

  if (isLoadingContext) {
    return (
      <div className="portal-content">
        <div className="loading-state">
          <div className="loading-spinner"></div>
          <p>Loading staff counter assignments...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="portal-content staff-queue-view">
      {/* 1. Header & Counter Selector Bar */}
      <div className="portal-content-header staff-header-bar">
        <div>
          <h2 className="portal-content-title">Live Queue Management</h2>
          <p className="portal-content-subtitle">
            Monitor real-time counter traffic, call customer tokens, and oversee active orders.
          </p>
        </div>

        {/* Live WebSocket Indicator & Manual Refresh */}
        <div className="header-status-controls">
          {currentStaffRole && (
            <span className="user-role-badge">
              Role: {currentStaffRole}
            </span>
          )}

          <div
            className={`ws-status-badge ${
              isConnected ? 'connected' : isReconnecting ? 'reconnecting' : 'disconnected'
            }`}
            title={`WebSocket: ${wsStatus}`}
          >
            <span className="ws-dot"></span>
            <span className="ws-status-text">
              {isConnected ? 'Live WebSocket' : isReconnecting ? 'Reconnecting...' : 'Offline (REST)'}
            </span>
          </div>

          <button
            type="button"
            className="btn btn-subtle btn-sm"
            onClick={() => {
              refreshQueueAndSession();
              fetchSessionOrders();
            }}
            disabled={isLoadingSession}
            title="Refresh queue and session data"
          >
            {isLoadingSession ? 'Refreshing...' : '↻ Refresh'}
          </button>
        </div>
      </div>

      {/* 2. Canteen & Counter Selector Controls */}
      <div className="staff-selector-panel">
        <div className="selector-group">
          <label className="selector-label" htmlFor="canteen-select">
            Assigned Canteen:
          </label>
          {canteens.length > 1 ? (
            <select
              id="canteen-select"
              className="form-select selector-input"
              value={selectedCanteenId || ''}
              onChange={(e) => selectCanteen(e.target.value)}
            >
              {canteens.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.code})
                </option>
              ))}
            </select>
          ) : canteens.length === 1 ? (
            <span className="selector-static-badge">{selectedCanteen?.name}</span>
          ) : (
            <span className="text-warning text-sm">No assigned canteens found</span>
          )}
        </div>

        <div className="selector-group">
          <label className="selector-label" htmlFor="counter-select">
            Active Counter:
          </label>
          {counters.length > 1 ? (
            <select
              id="counter-select"
              className="form-select selector-input"
              value={selectedCounterId || ''}
              onChange={(e) => selectCounter(e.target.value)}
            >
              {counters.map((ctr) => (
                <option key={ctr.id} value={ctr.id}>
                  Counter #{ctr.counter_number} — {ctr.name}
                </option>
              ))}
            </select>
          ) : counters.length === 1 ? (
            <span className="selector-static-badge">
              Counter #{selectedCounter?.counter_number} — {selectedCounter?.name}
            </span>
          ) : (
            <span className="text-warning text-sm">No counter assigned</span>
          )}
        </div>

        <div className="selector-group session-badge-group">
          <label className="selector-label">Session Status:</label>
          {activeSession ? (
            <span
              className={`status-pill ${
                activeSession.status === 'ACTIVE'
                  ? 'active'
                  : activeSession.status === 'PAUSED'
                  ? 'paused'
                  : 'closed'
              }`}
            >
              {activeSession.session_name} ({activeSession.status})
            </span>
          ) : (
            <span className="status-pill closed">No Active Session</span>
          )}
        </div>
      </div>

      {/* Error / Alert Banners */}
      {contextError && <div className="error-banner">{contextError}</div>}
      {actionError && <div className="error-banner">{actionError}</div>}
      {actionSuccess && (
        <div className="success-banner">
          <span>{actionSuccess}</span>
          <button
            type="button"
            className="btn-close-banner"
            onClick={() => setActionSuccess(null)}
          >
            &times;
          </button>
        </div>
      )}

      {/* 3. Inactive Session Alert */}
      {!activeSession && !isLoadingSession && (
        <div className="inactive-session-alert">
          <div className="alert-icon">⚠️</div>
          <div className="alert-content">
            <h4>No Active Service Session</h4>
            <p>
              Counter #{selectedCounter?.counter_number || '--'} does not currently have an active
              service session. A Canteen Manager must start a service session before tokens can be
              called or orders can be processed.
            </p>
          </div>
        </div>
      )}

      {/* 4. Live Queue Metrics Grid */}
      <div className="queue-metrics-grid">
        {/* Currently Serving Token */}
        <div className="queue-metric-card highlight-card">
          <span className="metric-label">Currently Serving</span>
          <div className="metric-value-huge">
            {queueStatus && queueStatus.current_serving_token > 0
              ? `#${queueStatus.current_serving_token}`
              : '—'}
          </div>
          <span className="metric-subtext">
            {queueStatus && queueStatus.current_serving_token > 0
              ? 'Token active at pickup counter'
              : 'No token called yet'}
          </span>
        </div>

        {/* Backend-provided Waiting Count */}
        <div className="queue-metric-card">
          <span className="metric-label">Orders Waiting</span>
          <div className="metric-value-huge text-warning">
            {queueStatus ? queueStatus.waiting_count : 0}
          </div>
          <span className="metric-subtext">Orders in line for this queue</span>
        </div>

        {/* Last Allocated Token */}
        <div className="queue-metric-card">
          <span className="metric-label">Last Allocated Token</span>
          <div className="metric-value-lg">
            {queueStatus && queueStatus.last_token_number > 0
              ? `#${queueStatus.last_token_number}`
              : 'None'}
          </div>
          <span className="metric-subtext">Highest token issued</span>
        </div>

        {/* Next Token to Serve */}
        <div className="queue-metric-card">
          <span className="metric-label">Next Up</span>
          <div className="metric-value-lg text-primary">
            {queueStatus && queueStatus.next_token_number
              ? `#${queueStatus.next_token_number}`
              : 'None'}
          </div>
          <span className="metric-subtext">Next token in sequence</span>
        </div>
      </div>

      {/* 5. Primary Queue Action: Serve Next or Cashier Read-Only View */}
      <div className="serve-next-action-card">
        <div className="serve-next-info">
          <h3>Queue Advancement Control</h3>
          <p>
            Calling next advances the active serving token atomically with optimistic concurrency
            protection. All connected customers receive an immediate live notification.
          </p>
        </div>

        <div className="serve-next-controls">
          {isCashier ? (
            <div className="cashier-mode-banner">
              <span className="cashier-lock-icon">🔒</span>
              <div>
                <strong>Cashier Mode (Read-Only)</strong>
                <p className="text-xs text-muted">
                  Queue advancement is restricted to Operators and Managers.
                </p>
              </div>
            </div>
          ) : (
            <button
              type="button"
              className="btn btn-primary btn-lg btn-serve-next"
              onClick={handleServeNext}
              disabled={isServeNextDisabled}
            >
              {isServingNext ? (
                <>
                  <span className="btn-spinner"></span> Calling Token...
                </>
              ) : hasTokensToServe ? (
                `Serve Next Token (#${queueStatus.next_token_number}) →`
              ) : (
                'Queue Clear (No Waiting Tokens)'
              )}
            </button>
          )}
        </div>
      </div>

      {/* 6. Active Queue Overview & Recent Orders Feed */}
      <div className="queue-summary-section">
        <div className="section-header-row">
          <div>
            <h3 className="section-title">Active Orders in Counter Queue</h3>
            <span className="section-count-tag">
              {sessionOrders.length} total • {inPrepCount} in prep • {readyCount} ready for pickup
            </span>
          </div>

          <Link to="/staff/orders" className="btn btn-outline btn-sm">
            Open Kitchen Orders &rarr;
          </Link>
        </div>

        {isLoadingOrders ? (
          <div className="loading-state-inline">
            <div className="loading-spinner"></div>
            <span>Loading active orders...</span>
          </div>
        ) : sessionOrders.length === 0 ? (
          <div className="empty-state-box">
            <p>No active orders currently placed in this counter session.</p>
          </div>
        ) : (
          <div className="queue-orders-mini-table">
            <div className="mini-table-header">
              <span>Token</span>
              <span>Order #</span>
              <span>Items</span>
              <span>Status</span>
              <span>Time Placed</span>
            </div>
            {sessionOrders.map((order) => (
              <div
                key={order.id}
                className={`mini-table-row ${
                  queueStatus && order.token_number === queueStatus.current_serving_token
                    ? 'row-serving'
                    : ''
                }`}
              >
                <span className="token-cell">
                  <strong>#{order.token_number}</strong>
                  {queueStatus && order.token_number === queueStatus.current_serving_token && (
                    <span className="serving-now-badge">SERVING</span>
                  )}
                </span>
                <span className="order-num-cell">#{order.order_number}</span>
                <span className="items-summary-cell">
                  {order.items && order.items.length > 0
                    ? order.items
                        .map((it) => `${it.quantity}x ${it.item_name_snapshot}`)
                        .join(', ')
                    : '—'}
                </span>
                <span className="status-cell">
                  <span
                    className={`order-status-badge badge-${(order.status || '').toLowerCase()}`}
                  >
                    {order.status}
                  </span>
                </span>
                <span className="time-cell">
                  {order.placed_at ? new Date(order.placed_at).toLocaleTimeString() : '—'}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
