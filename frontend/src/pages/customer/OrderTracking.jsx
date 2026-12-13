/**
 * Live Customer Order Tracking & Queue Status Page for SQMS.
 *
 * Route: /customer/orders/:orderId
 *
 * Implements Stage 9.8 (with Post-Implementation Corrections):
 * - Fetches authoritative order details via GET /api/v1/orders/:orderId.
 * - Enforces customer ownership: returns 404 for unauthorized access.
 * - Displays order lifecycle stepper (PLACED -> IN_PREPARATION -> READY_FOR_PICKUP -> COMPLETED).
 * - Displays dedicated CANCELLED view with reason if cancelled.
 * - Dual queue comparison hero: Customer's Allocated Token vs Currently Serving Token.
 * - Accurate waiting count presentation using backend-provided metric ("Orders waiting in this queue").
 * - Neutral, truthful queue guidance messages without token subtraction or position inference.
 * - Live real-time WebSocket updates via useOrderUpdates:
 *   - order.status_changed
 *   - order.cancelled
 *   - queue.updated
 * - Displays snapshotted item lines, unit prices, notes, and authoritative totals.
 * - Customer cancellation with duplicate-click protection and HTTP 409 reconciliation.
 * - Honest fallback to Session #<id> when historical counter context is inactive or closed.
 */

import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { useParams, useLocation, Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { orderService } from '../../services/orderService.js';
import { canteenService } from '../../services/canteenService.js';
import { asyncPoolSettled, fetchAllPages } from '../../services/paginationUtils.js';
import counterDisplayName from '../../utils/counterDisplayName.js';
import { useOrderUpdates } from '../../hooks/useOrderUpdates.js';
import { WS_STATUS } from '../../services/websocketService.js';

// Progression stages order
const STAGES = [
  { key: 'PLACED', label: 'Order Placed', icon: ' ' },
  { key: 'IN_PREPARATION', label: 'Preparing in Kitchen', icon: ' ' },
  { key: 'READY_FOR_PICKUP', label: 'Ready for Pickup', icon: ' ' },
  { key: 'COMPLETED', label: 'Collected & Completed', icon: '✓' },
];

export default function OrderTracking() {
  const { orderId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { token } = useAuth();

  // Order & queue states
  const [order, setOrder] = useState(() => location.state?.order || null);
  const [queueStatus, setQueueStatus] = useState(null);
  const [canteen, setCanteen] = useState(() => location.state?.canteen || null);
  const [counter, setCounter] = useState(() => location.state?.counter || null);

  const [isLoading, setIsLoading] = useState(!order);
  const [errorMessage, setErrorMessage] = useState(null);
  const [isNotFound, setIsNotFound] = useState(false);
  const orderRequestIdRef = useRef(0);
  const trackingRequestIdRef = useRef(0);
  const trackingControllerRef = useRef(null);

  // Cancellation modal state
  const [showCancelModal, setShowCancelModal] = useState(false);
  const [cancelReason, setCancelReason] = useState('');
  const [isCancelling, setIsCancelling] = useState(false);
  const [cancelError, setCancelError] = useState(null);

  // 1. Fetch authoritative order details from backend
  const fetchOrder = useCallback(
    async (signal, { silent = false } = {}) => {
      const requestId = ++orderRequestIdRef.current;
      if (!silent) {
        setIsLoading(true);
        setErrorMessage(null);
        setIsNotFound(false);
      }

      try {
        const fetchedOrder = await orderService.getOrderDetails(orderId, {
          token,
          signal,
        });
        if (signal?.aborted || requestId !== orderRequestIdRef.current) return null;
        setOrder(fetchedOrder);
        return fetchedOrder;
      } catch (err) {
        if (err.name === 'AbortError' || requestId !== orderRequestIdRef.current) return null;
        if (!silent) {
          if (err.status === 404) {
            setIsNotFound(true);
            setErrorMessage('Order not found or access denied.');
          } else {
            setErrorMessage(err.message || 'Unable to retrieve order details.');
          }
        }
        return null;
      } finally {
        if (!silent && requestId === orderRequestIdRef.current) setIsLoading(false);
      }
    },
    [orderId, token]
  );

  // 2. Resolve counter & canteen details and fetch queue metrics (Task 5: Historical Context Audit)
  const resolveQueueData = useCallback(
    async (orderData, signal, isCurrent = () => true) => {
      if (!orderData) return;

      // If the order has reached a terminal state, live queue polling is not required
      if (orderData.status === 'COMPLETED' || orderData.status === 'CANCELLED') {
        if (!signal?.aborted && isCurrent()) setQueueStatus(null);
        return;
      }

      try {
        // If canteen and counter are already reliably known from current session navigation
        if (canteen?.id && counter?.id) {
          const q = await canteenService.getQueueStatus(canteen.id, counter.id, {
            token,
            signal,
          });
          if (signal?.aborted || !isCurrent()) return;
          setQueueStatus(q);
          return;
        }

        // Search active canteens and counters strictly matching the order's session_id
        const canteensResult = await fetchAllPages(
          (page, size, requestSignal) =>
            canteenService.listCanteens({ token, page, size, signal: requestSignal }),
          { pageSize: 100, signal }
        );
        if (signal?.aborted || !isCurrent()) return;
        const canteensList = canteensResult.items || [];
        const counterResults = await asyncPoolSettled(5, canteensList, async (c) => {
          const countersResult = await fetchAllPages(
            (page, size, requestSignal) =>
              canteenService.listCounters(c.id, { token, page, size, signal: requestSignal }),
            { pageSize: 100, signal }
          );
          return (countersResult.items || []).map((cnt) => ({ canteen: c, counter: cnt }));
        });
        const scopedCounters = counterResults
          .filter((result) => result.status === 'fulfilled')
          .flatMap((result) => result.value);
        if (signal?.aborted || !isCurrent()) return;

        // Check small batches so a match can stop further requests. A paginated
        // ACTIVE-session list returns an empty 200 page when a counter is idle,
        // avoiding expected 404 responses from /sessions/active.
        for (let start = 0; start < scopedCounters.length; start += 10) {
          const batch = scopedCounters.slice(start, start + 10);
          const sessionResults = await asyncPoolSettled(5, batch, async ({ canteen: c, counter: cnt }) => {
            const sessionsResult = await canteenService.listSessions(c.id, cnt.id, {
              token,
              status: 'ACTIVE',
              page: 1,
              size: 1,
              signal,
            });
            const activeSession = sessionsResult.items?.[0] || null;
            return activeSession?.id === orderData.session_id ? { canteen: c, counter: cnt } : null;
          });
          const matchingContext = sessionResults.find(
            (result) => result.status === 'fulfilled' && result.value
          )?.value;

          if (matchingContext) {
            if (signal?.aborted || !isCurrent()) return;
            setCanteen(matchingContext.canteen);
            setCounter(matchingContext.counter);
            const q = await canteenService.getQueueStatus(
              matchingContext.canteen.id,
              matchingContext.counter.id,
              { token, signal }
            );
            if (signal?.aborted || !isCurrent()) return;
            setQueueStatus(q);
            return;
          }
        }
      } catch (err) {
        if (err.name === 'AbortError') return;
        // Non-blocking for queue metrics: retain honest Session #<id> fallback without fabricating
        console.warn('Unable to resolve live queue metrics for order:', err);
      }
    },
    [canteen?.id, counter?.id, token]
  );

  const reconcileTracking = useCallback(async (signal, { silent = false } = {}) => {
    const requestId = ++trackingRequestIdRef.current;
    const isCurrent = () => requestId === trackingRequestIdRef.current;
    const loaded = await fetchOrder(signal, { silent });
    if (!loaded || signal?.aborted || !isCurrent()) return;
    await resolveQueueData(loaded, signal, isCurrent);
  }, [fetchOrder, resolveQueueData]);

  useEffect(() => {
    const abortController = new AbortController();
    trackingControllerRef.current = abortController;
    reconcileTracking(abortController.signal);

    return () => {
      abortController.abort();
      trackingRequestIdRef.current++;
      orderRequestIdRef.current++;
    };
  }, [reconcileTracking]);

  useEffect(() => () => {
    trackingControllerRef.current?.abort();
    trackingRequestIdRef.current++;
    orderRequestIdRef.current++;
  }, []);

  const reconcileAfterReconnect = useCallback(() => {
    trackingControllerRef.current?.abort();
    const controller = new AbortController();
    trackingControllerRef.current = controller;
    return reconcileTracking(controller.signal, { silent: true });
  }, [reconcileTracking]);

  // 3. Real-time WebSocket event handler
  const handleWebSocketEvent = useCallback(
    (event) => {
      if (!event || !event.type || !event.data) return;

      // Handle order status updates
      if (event.type === 'order.status_changed' || event.type === 'order.cancelled') {
        if (String(event.data.order_id) === String(orderId)) {
          setOrder((prev) => {
            if (!prev) return prev;
            return {
              ...prev,
              status: event.data.status,
              cancellation_reason: event.data.cancellation_reason || prev.cancellation_reason,
              cancelled_at: event.data.cancelled_at || prev.cancelled_at,
              updated_at: event.data.updated_at || new Date().toISOString(),
            };
          });
        }
      }

      // Handle live queue serving token advancements
      if (event.type === 'queue.updated') {
        if (order && event.data.session_id === order.session_id) {
          setQueueStatus((prev) => ({
            ...prev,
            session_id: event.data.session_id,
            counter_id: event.data.counter_id,
            current_serving_token: event.data.current_serving_token,
            waiting_count: event.data.waiting_count,
            updated_at: new Date().toISOString(),
          }));
        }
      }
    },
    [orderId, order]
  );

  const { connectionStatus } = useOrderUpdates({
    token,
    onEvent: handleWebSocketEvent,
    onReconnect: reconcileAfterReconnect,
    enabled: Boolean(token),
  });

  // 4. Handle customer cancellation (Task 4: Cancellation UI Verification & Guarding)
  const handleCancelOrder = async () => {
    if (!order || isCancelling) return;
    setIsCancelling(true);
    setCancelError(null);

    try {
      const updated = await orderService.cancelOrder(order.id, {
        cancellationReason: cancelReason.trim() || 'Cancelled by customer',
        token,
      });
      // Authoritative order updated upon 200 OK from server
      setOrder(updated);
      setShowCancelModal(false);
    } catch (err) {
      // Failed cancellation does NOT falsely set order to CANCELLED
      setCancelError(err.message || 'Unable to cancel order.');

      // If backend returned HTTP 409 Conflict (e.g. order already transitioned to IN_PREPARATION),
      // re-fetch authoritative order so the stepper and buttons reflect the new backend state immediately
      if (err.status === 409) {
        fetchOrder();
      }
    } finally {
      setIsCancelling(false);
    }
  };

  // Determine active stage index for progression stepper
  const currentStageIndex = useMemo(() => {
    if (!order) return 0;
    if (order.status === 'CANCELLED') return -1;
    if (order.status === 'PENDING' || order.status === 'PLACED') return 0;
    if (order.status === 'IN_PREPARATION') return 1;
    if (order.status === 'READY_FOR_PICKUP') return 2;
    if (order.status === 'COMPLETED') return 3;
    return 0;
  }, [order]);

  // Stepper progress line width percentage
  const progressPercent = useMemo(() => {
    if (currentStageIndex <= 0) return 0;
    return (currentStageIndex / (STAGES.length - 1)) * 100;
  }, [currentStageIndex]);

  // Can this order still be cancelled by the customer? (Only in PENDING or PLACED)
  const isCancellable = Boolean(
    order && (order.status === 'PENDING' || order.status === 'PLACED')
  );

  // 5. Accurate Queue Guidance Message Generator (Task 1: Correct queue-position messaging)
  const getQueueGuidanceMessage = () => {
    if (!order) return null;

    if (order.status === 'READY_FOR_PICKUP') {
      return (
        <span style={{ color: 'var(--color-accent)' }}>
            Show token {order.token_number} at the counter.
        </span>
      );
    }

    if (order.status === 'COMPLETED') {
      return (
        <span>
          Order collected.
        </span>
      );
    }

    if (order.status === 'CANCELLED') {
      return (
        <span style={{ color: '#f87171' }}>
          Order cancelled.
        </span>
      );
    }

    if (order.status === 'IN_PREPARATION') {
      return (
        <span>
            We will notify you when your order is ready.
        </span>
      );
    }

    // Non-terminal queue states (PENDING, PLACED)
    if (queueStatus && typeof queueStatus.current_serving_token === 'number') {
      if (queueStatus.current_serving_token > 0 && order.token_number === queueStatus.current_serving_token) {
        return (
          <span style={{ color: '#34d399' }}>
              <strong>Your token is being called.</strong> Please go to the counter.
          </span>
        );
      }

      if (queueStatus.current_serving_token > 0 && order.token_number < queueStatus.current_serving_token) {
        return (
          <span>
              Your token was called. Check with counter staff.
          </span>
        );
      }
    }

    // Default neutral queue guidance: NO subtraction arithmetic, NO inference of exact queue position or wait times
    return (
      <span>
          Your order is waiting. We will notify you when preparation begins.
      </span>
    );
  };

  return (
    <div className="portal-content sqms-customer-page sqms-tracking-page">
      {/* Top Toolbar */}
      <div className="discovery-toolbar">
        <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
          <Link to="/customer/orders" className="btn btn-subtle btn-sm">
            Order history
          </Link>
          <span className="text-muted text-xs">/ Order {orderId}</span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
          {/* Live update status */}
          <div className={`ws-status-badge ${connectionStatus}`}>
            <span
              className={`ws-dot ${
                connectionStatus === WS_STATUS.CONNECTED
                  ? 'ws-dot-connected'
                  : connectionStatus === WS_STATUS.RECONNECTING
                  ? 'ws-dot-reconnecting'
                  : 'ws-dot-disconnected'
              }`}
            ></span>
            <span>
              {connectionStatus === WS_STATUS.CONNECTED
                ? 'Live updates'
                : connectionStatus === WS_STATUS.RECONNECTING
                ? 'Reconnecting'
                : 'Updates paused'}
            </span>
          </div>

          <button
            type="button"
            className="btn btn-outline btn-sm"
            onClick={() => {
              reconcileTracking();
            }}
            disabled={isLoading}
          >
            {isLoading ? 'Refreshing...' : '↻ Refresh Status'}
          </button>
        </div>
      </div>

      {/* Loading State */}
      {isLoading && (
        <div className="state-container">
          <div className="loading-spinner"></div>
          <p className="state-desc">Loading order...</p>
        </div>
      )}

      {/* 404 / Unauthorized State */}
      {!isLoading && isNotFound && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">Order Not Found</h4>
          <p className="state-desc">
            The requested order does not exist, or you do not have permission to view it.
          </p>
          <Link to="/customer/orders" className="btn btn-primary btn-sm">
            Return to My Orders
          </Link>
        </div>
      )}

      {/* Generic Error State */}
      {!isLoading && !isNotFound && errorMessage && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">Unable to Load Order</h4>
          <p className="state-desc">{errorMessage}</p>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => reconcileTracking()}
          >
            Retry Loading
          </button>
        </div>
      )}

      {/* Main Order Tracking View */}
      {!isLoading && !errorMessage && order && (
        <>
          {/* Header Banner: Order ID, Canteen/Counter, and Timestamps */}
          <div className="canteen-detail-banner" style={{ marginBottom: '1.5rem' }}>
            <div className="canteen-banner-top">
              <div className="canteen-banner-info">
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                  <h2 className="canteen-banner-title" style={{ margin: 0 }}>
                    Order {order.order_number}
                  </h2>
                  <span className="counter-number-badge">
                    {counter?.name ? `Counter ${counter.counter_number || order.counter_id} · ${counterDisplayName(counter) || counter.name}` : `Session ${order.session_id}`}
                  </span>
                </div>

                <div className="canteen-banner-chips" style={{ marginTop: '0.5rem' }}>
                  {canteen && (
                    <span className="canteen-meta-item">
                        {canteen.name} ({canteen.code})
                    </span>
                  )}
                  <span className="canteen-meta-item">
                      Placed on {new Date(order.placed_at || order.created_at).toLocaleString()}
                  </span>
                  {order.updated_at && (
                    <span className="canteen-meta-item text-xs text-muted">
                      Updated: {new Date(order.updated_at).toLocaleTimeString()}
                    </span>
                  )}
                </div>
              </div>

              {isCancellable && (
                <button
                  type="button"
                  className="btn btn-outline btn-sm"
                  style={{ color: 'var(--color-danger)', borderColor: 'rgba(239, 68, 68, 0.4)' }}
                  onClick={() => {
                    setCancelError(null);
                    setShowCancelModal(true);
                  }}
                >
                  Cancel Order
                </button>
              )}
            </div>
          </div>

          {/* Cancelled Banner if Order was Cancelled */}
          {order.status === 'CANCELLED' && (
            <div className="alert-notice alert-danger" style={{ marginBottom: '1.5rem' }} role="alert">
              <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.75rem' }}>
                <span style={{ fontSize: '1.3rem' }}>✕</span>
                <div>
                  <strong>Order Cancelled</strong>
                  {order.cancellation_reason && (
                    <div style={{ marginTop: '0.25rem', fontSize: '0.85rem' }}>
                      Reason: &ldquo;{order.cancellation_reason}&rdquo;
                    </div>
                  )}
                  {order.cancelled_at && (
                    <div className="text-xs text-muted" style={{ marginTop: '0.2rem' }}>
                      Cancelled on {new Date(order.cancelled_at).toLocaleString()}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Order Lifecycle Progress Stepper (Hidden if Cancelled) */}
          {order.status !== 'CANCELLED' && (
            <div className="status-tracker-card">
              <h4 style={{ margin: 0, fontSize: '1rem', color: 'var(--color-text-main)' }}>
                Order Progression
              </h4>

              <div className="stepper-container">
                <div className="stepper-progress-bg"></div>
                <div
                  className="stepper-progress-fill"
                  style={{ width: `${progressPercent}%` }}
                ></div>

                {STAGES.map((stage, idx) => {
                  const isCompleted = idx < currentStageIndex;
                  const isActive = idx === currentStageIndex;

                  return (
                    <div
                      key={stage.key}
                      className={`stepper-step ${isCompleted ? 'completed' : ''} ${
                        isActive ? 'active' : ''
                      }`}
                    >
                      <div className="stepper-node">
                        {isCompleted ? '✓' : stage.icon}
                      </div>
                      <div className="stepper-label">{stage.label}</div>
                    </div>
                  );
                })}
              </div>

              {/* Status Notice */}
              <div style={{ textAlign: 'center', marginTop: '1.25rem' }}>
                {order.status === 'READY_FOR_PICKUP' ? (
                  <span
                    className="status-pill healthy"
                    style={{ fontSize: '0.9rem', padding: '0.4rem 1rem' }}
                  >
                    Ready for pickup
                  </span>
                ) : order.status === 'IN_PREPARATION' ? (
                  <span
                    className="status-pill"
                    style={{
                      fontSize: '0.85rem',
                      padding: '0.35rem 0.85rem',
                      backgroundColor: 'rgba(245, 158, 11, 0.2)',
                      color: '#fbbf24',
                    }}
                  >
                    In preparation
                  </span>
                ) : order.status === 'COMPLETED' ? (
                  <span
                    className="status-pill"
                    style={{
                      fontSize: '0.85rem',
                      padding: '0.35rem 0.85rem',
                      backgroundColor: 'rgba(148, 163, 184, 0.2)',
                      color: '#cbd5e1',
                    }}
                  >
                    Completed
                  </span>
                ) : (
                  <span
                    className="status-pill checking"
                    style={{ fontSize: '0.85rem', padding: '0.35rem 0.85rem' }}
                  >
                    In queue
                  </span>
                )}
              </div>
            </div>
          )}

          {/* Dual Queue & Token Comparison Hero */}
          <div className="queue-comparison-hero">
            {/* Left Box: Customer's Allocated Token */}
            <div className="queue-metric-box">
                  <span className="queue-metric-label">Your Token</span>
              <div className="queue-metric-num" style={{ color: 'var(--color-primary)' }}>
                {order.token_number}
              </div>
            </div>

            {/* Right Box: Counter's Currently Serving Token (Task 2: Correct waiting-count presentation) */}
            <div className="queue-metric-box serving-box">
                  <span className="queue-metric-label">Now Serving</span>
              <div
                className="queue-metric-num"
                style={{
                  color:
                    queueStatus?.current_serving_token !== undefined && queueStatus.current_serving_token > 0
                      ? '#34d399'
                      : 'var(--color-text-muted)',
                }}
              >
                {queueStatus?.current_serving_token !== undefined && queueStatus.current_serving_token > 0
                  ? `${queueStatus.current_serving_token}`
                  : '—'}
              </div>
              {(order.status === 'COMPLETED' || order.status === 'CANCELLED') ? null : <div className="queue-metric-sub">
                {queueStatus && typeof queueStatus.waiting_count === 'number' ? (
                  <span>
                    <strong>{queueStatus.waiting_count}</strong> waiting
                  </span>
                ) : queueStatus && queueStatus.session_status && queueStatus.session_status !== 'ACTIVE' ? (
                  <span>Session {queueStatus.session_status.toLowerCase()}</span>
                ) : (
                  <span>Queue details unavailable</span>
                )}
              </div>}
            </div>
          </div>

          {/* Accurate Queue Guidance Box (Task 1: Correct queue-position messaging) */}
          <div
            style={{
              backgroundColor: 'rgba(15, 23, 42, 0.5)',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--border-radius-md)',
              padding: '1rem 1.25rem',
              marginBottom: '1.5rem',
              fontSize: '0.875rem',
              color: 'var(--color-text-muted)',
              lineHeight: 1.5,
            }}
          >
            {getQueueGuidanceMessage()}
          </div>

          {/* Snapshotted Items Breakdown */}
          <div className="confirmation-items-card">
            <h4
              style={{
                fontSize: '1.1rem',
                fontWeight: 700,
                color: 'var(--color-text-main)',
                marginBottom: '1rem',
                paddingBottom: '0.75rem',
                borderBottom: '1px solid rgba(255, 255, 255, 0.08)',
              }}
            >
              Order items
            </h4>

            {order.items && order.items.length > 0 ? (
              order.items.map((item) => (
                <div key={item.id} className="confirmation-item-row">
                  <div>
                    <div style={{ fontWeight: 600, color: 'var(--color-text-main)' }}>
                      {item.item_name_snapshot} &times; {item.quantity}
                    </div>
                    <div className="text-xs text-muted">
                      ₹{parseFloat(item.unit_price).toFixed(2)} each
                      {item.notes && <span> &bull; Note: &ldquo;{item.notes}&rdquo;</span>}
                    </div>
                  </div>
                  <div style={{ fontWeight: 700, color: 'var(--color-text-main)' }}>
                    ₹{parseFloat(item.subtotal).toFixed(2)}
                  </div>
                </div>
              ))
            ) : (
              <p className="text-muted text-sm">Order items are unavailable.</p>
            )}

            {/* Special Instructions if present */}
            {order.special_instructions && (
              <div
                style={{
                  marginTop: '1rem',
                  padding: '0.75rem',
                  backgroundColor: 'rgba(15, 23, 42, 0.5)',
                  borderRadius: 'var(--border-radius-sm)',
                  fontSize: '0.85rem',
                }}
              >
                <span className="text-muted">Special Instructions:</span>{' '}
                <strong>{order.special_instructions}</strong>
              </div>
            )}

            {/* Authoritative Total */}
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'baseline',
                marginTop: '1.25rem',
                paddingTop: '1rem',
                borderTop: '1px solid rgba(255, 255, 255, 0.08)',
              }}
            >
              <span style={{ fontSize: '1.05rem', fontWeight: 600 }}>Total Paid / Billed</span>
              <span
                style={{
                  fontSize: '1.5rem',
                  fontWeight: 900,
                  color: 'var(--color-primary)',
                }}
              >
                ₹{parseFloat(order.total_amount).toFixed(2)}
              </span>
            </div>
          </div>
        </>
      )}

      {/* Cancellation Modal Dialog (Task 4: Cancellation UI Guarding) */}
      {showCancelModal && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.7)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '1rem',
          }}
        >
          <div
            style={{
              backgroundColor: 'var(--color-bg-card)',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--border-radius-lg)',
              padding: '1.75rem',
              maxWidth: '440px',
              width: '100%',
              display: 'flex',
              flexDirection: 'column',
              gap: '1rem',
            }}
          >
            <h3 style={{ margin: 0, fontSize: '1.2rem', color: 'var(--color-text-main)' }}>
              Cancel Order {order?.order_number}?
            </h3>
            <p style={{ margin: 0, fontSize: '0.875rem', color: 'var(--color-text-muted)' }}>
              Orders can only be cancelled while in <strong>PENDING</strong> or <strong>PLACED</strong> status.
              Once preparation begins in the kitchen, cancellation is no longer possible.
            </p>

            {cancelError && (
              <div className="alert-notice alert-danger" style={{ fontSize: '0.8rem' }}>
                {cancelError}
              </div>
            )}

            <div>
              <label
                htmlFor="cancel-reason"
                className="text-xs text-muted"
                style={{ display: 'block', marginBottom: '0.35rem' }}
              >
                Reason for cancellation (Optional, max 255 chars):
              </label>
              <input
                id="cancel-reason"
                type="text"
                className="cart-item-notes-input"
                placeholder="e.g., Ordered by mistake, change of plan..."
                maxLength={255}
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                disabled={isCancelling}
              />
            </div>

            <div style={{ display: 'flex', gap: '0.75rem', justifyContent: 'flex-end', marginTop: '0.5rem' }}>
              <button
                type="button"
                className="btn btn-subtle btn-sm"
                onClick={() => {
                  setShowCancelModal(false);
                  setCancelError(null);
                }}
                disabled={isCancelling}
              >
                Keep Order
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                style={{ backgroundColor: 'var(--color-danger)', borderColor: 'var(--color-danger)' }}
                onClick={handleCancelOrder}
                disabled={isCancelling}
              >
                {isCancelling ? 'Cancelling...' : 'Confirm Cancellation'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
