/**
 * Staff Kitchen Orders & Order Fulfillment Component for SQMS.
 *
 * Implements Stage 9.9 Phase 3 & Gap Closure:
 * - Scoped order listing by assigned canteen, counter, and active service session
 * - Multi-counter switching with in-flight race condition protection
 * - CASHIER read-only enforcement: status transition and cancellation controls hidden for Cashiers
 * - Counter-isolated WebSocket updates (events for other counters do not mutate state)
 * - Status filter tabs: All Active, Placed, In Preparation, Ready for Pickup, Completed, Cancelled
 * - Order cards displaying order number, token number, items, preparation notes, special instructions
 * - Expandable order detail view with complete snapshots and lifecycle timestamps
 * - Authoritative forward status transitions and staff cancellation for Operators/Managers
 */

import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { useStaff } from '../../context/StaffContext.jsx';
import { staffService } from '../../services/staffService.js';
import ModalShell from '../../components/ModalShell.jsx';
import AppIcon from '../../components/AppIcon.jsx';

const STATUS_FILTERS = [
  { id: 'ACTIVE', label: 'All Active' },
  { id: 'PLACED', label: 'Placed' },
  { id: 'IN_PREPARATION', label: 'In Prep' },
  { id: 'READY_FOR_PICKUP', label: 'Ready for Pickup' },
  { id: 'COMPLETED', label: 'Completed' },
  { id: 'CANCELLED', label: 'Cancelled' },
];

const EMPTY_FILTER_LABELS = {
  ACTIVE: 'active',
  ALL: 'orders',
  PLACED: 'placed',
  IN_PREPARATION: 'in preparation',
  READY_FOR_PICKUP: 'ready for pickup',
  COMPLETED: 'completed',
  CANCELLED: 'cancelled',
};

export default function StaffOrders() {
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
    isLoadingSession,
    refreshQueueAndSession,
    wsStatus,
    isConnected,
    isReconnecting,
    lastStaffEvent,
    currentStaffRole,
    isCashier,
    canMutateOrders,
  } = useStaff();

  // Orders list state
  const [orders, setOrders] = useState([]);
  const [isLoadingOrders, setIsLoadingOrders] = useState(false);
  const [activeFilter, setActiveFilter] = useState('ACTIVE');
  const [searchQuery, setSearchQuery] = useState('');

  // Order detail & action state
  const [expandedOrderId, setExpandedOrderId] = useState(null);
  const [updatingOrderId, setUpdatingOrderId] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [actionSuccess, setActionSuccess] = useState(null);

  // Cancellation modal state
  const [cancellationTarget, setCancellationTarget] = useState(null);
  const [cancellationReason, setCancellationReason] = useState('');
  const [isSubmittingCancellation, setIsSubmittingCancellation] = useState(false);

  // In-flight request tracking for counter switching race-condition prevention
  const ordersReqIdRef = useRef(0);

  useEffect(() => () => {
    ordersReqIdRef.current++;
  }, []);

  // Immediately clear previous counter's orders when counter changes
  useEffect(() => {
    ordersReqIdRef.current++;
    setOrders([]);
    setActionError(null);
    setActionSuccess(null);
  }, [selectedCounterId]);

  // Fetch session orders with race-condition guard
  const fetchOrders = useCallback(async () => {
    if (!token || !selectedCanteenId || !selectedCounterId || !activeSession) {
      setOrders([]);
      return;
    }

    const currentReqId = ++ordersReqIdRef.current;
    const targetCanteenId = selectedCanteenId;
    const targetCounterId = selectedCounterId;
    const targetSessionId = activeSession.id;

    setIsLoadingOrders(true);
    setActionError(null);

    try {
      const filterParam = activeFilter === 'ACTIVE' ? null : activeFilter;
      const response = await staffService.listSessionOrders({
        canteenId: targetCanteenId,
        counterId: targetCounterId,
        sessionId: targetSessionId,
        size: 100,
        status: filterParam,
        token,
      });

      // Discard response if counter or session changed while in flight
      if (currentReqId !== ordersReqIdRef.current) return;
      if (String(selectedCounterId) !== String(targetCounterId)) return;
      if (String(activeSession?.id) !== String(targetSessionId)) return;

      setOrders(response.items || []);
    } catch (err) {
      if (currentReqId !== ordersReqIdRef.current) return;
      console.error('[StaffOrders] Failed to fetch session orders:', err);
      setActionError(err.message || 'Failed to fetch session orders.');
    } finally {
      if (currentReqId === ordersReqIdRef.current) {
        setIsLoadingOrders(false);
      }
    }
  }, [token, selectedCanteenId, selectedCounterId, activeSession, activeFilter]);

  useEffect(() => {
    fetchOrders();
  }, [fetchOrders]);

  // React to incoming WebSocket notifications with strict counter isolation
  useEffect(() => {
    if (!lastStaffEvent) return;

    const { type, data } = lastStaffEvent;

    // Strict counter isolation: ignore event if counter_id is present and does not match
    if (data.counter_id && String(data.counter_id) !== String(selectedCounterId)) {
      return;
    }

    if (activeSession && String(data.session_id) === String(activeSession.id)) {
      if (type === 'order.created' || type === 'order.status_changed' || type === 'order.cancelled') {
        fetchOrders();
      }
    }
  }, [lastStaffEvent, activeSession, selectedCounterId, fetchOrders]);

  // Status transition handler (guarded by canMutateOrders)
  const handleUpdateStatus = async (order, targetStatus, reason = null) => {
    if (!order || !activeSession || updatingOrderId || !canMutateOrders) return;

    setUpdatingOrderId(order.id);
    setActionError(null);
    setActionSuccess(null);

    try {
      const updatedOrder = await staffService.updateStaffOrderStatus({
        canteenId: selectedCanteenId,
        counterId: selectedCounterId,
        sessionId: activeSession.id,
        orderId: order.id,
        status: targetStatus,
        cancellationReason: reason,
        token,
      });

      setActionSuccess(
        `Order ${updatedOrder.order_number} (Token ${updatedOrder.token_number}) updated to ${updatedOrder.status}.`
      );

      // Reconcile list
      fetchOrders();
      refreshQueueAndSession();
    } catch (err) {
      console.error('[StaffOrders] Status update failed:', err);
      setActionError(err.message || 'Failed to update order status.');
      // Reconcile server truth on 409 or other errors
      fetchOrders();
    } finally {
      setUpdatingOrderId(null);
    }
  };

  // Open cancellation modal
  const openCancelModal = (order) => {
    if (!canMutateOrders) return;
    setCancellationTarget(order);
    setCancellationReason('');
    setActionError(null);
  };

  // Submit staff cancellation
  const confirmCancel = async () => {
    if (!cancellationTarget || !canMutateOrders) return;

    setIsSubmittingCancellation(true);
    try {
      await handleUpdateStatus(cancellationTarget, 'CANCELLED', cancellationReason);
      setCancellationTarget(null);
      setCancellationReason('');
    } finally {
      setIsSubmittingCancellation(false);
    }
  };

  // Filter orders by active view and search query
  const filteredOrders = orders.filter((order) => {
    // Tab filtering
    if (activeFilter === 'ACTIVE') {
      if (order.status === 'COMPLETED' || order.status === 'CANCELLED') {
        return false;
      }
    } else if (activeFilter !== 'ALL') {
      if (order.status !== activeFilter) {
        return false;
      }
    }

    // Search query filtering
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      const matchToken = String(order.token_number).includes(q);
      const matchOrderNum = (order.order_number || '').toLowerCase().includes(q);
      const matchItem = (order.items || []).some((it) =>
        (it.item_name_snapshot || '').toLowerCase().includes(q)
      );
      return matchToken || matchOrderNum || matchItem;
    }

    return true;
  });

  return (
    <div className="portal-content staff-orders-view sqms-ops-page sqms-staff-page sqms-staff-orders">
      {/* 1. Header Bar */}
      <div className="portal-content-header staff-header-bar">
        <div>
          <h2 className="portal-content-title">Kitchen Orders</h2>
          <p className="portal-content-subtitle">
            Prepare orders and mark them ready for pickup.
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
            title={`Live connection: ${wsStatus}`}
          >
            <span className="ws-dot"></span>
            <span className="ws-status-text">
              {isConnected ? 'Live' : isReconnecting ? 'Reconnecting...' : 'Offline'}
            </span>
          </div>

          <button
            type="button"
            className="btn btn-subtle btn-sm"
            onClick={fetchOrders}
            disabled={isLoadingOrders}
            title="Refresh order list"
          >
            {isLoadingOrders ? 'Refreshing...' : 'Refresh'}
          </button>
        </div>
      </div>

      {/* 2. Canteen & Counter Selector Controls */}
      <div className="staff-selector-panel">
        <div className="selector-group">
          <label className="selector-label" htmlFor="canteen-select-orders">
            Canteen:
          </label>
          {canteens.length > 1 ? (
            <select
              id="canteen-select-orders"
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
          ) : (
            <span className="selector-static-badge">{selectedCanteen?.name || '—'}</span>
          )}
        </div>

        <div className="selector-group">
          <label className="selector-label" htmlFor="counter-select-orders">
            Counter:
          </label>
          {counters.length > 1 ? (
            <select
              id="counter-select-orders"
              className="form-select selector-input"
              value={selectedCounterId || ''}
              onChange={(e) => selectCounter(e.target.value)}
            >
              {counters.map((ctr) => (
                <option key={ctr.id} value={ctr.id}>
                  Counter {ctr.counter_number} — {ctr.name}
                </option>
              ))}
            </select>
          ) : (
            <span className="selector-static-badge">
              Counter {selectedCounter?.counter_number || '—'} — {selectedCounter?.name || '—'}
            </span>
          )}
        </div>

        <div className="selector-group session-badge-group">
          <label className="selector-label">Session:</label>
          {activeSession ? (
            <span className="status-pill active">
              {activeSession.session_name} ({activeSession.status})
            </span>
          ) : (
            <span className="status-pill closed">No Active Session</span>
          )}
        </div>
      </div>

      {/* Error / Success Banners */}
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

      {/* 3. Inactive Session Warning */}
      {!activeSession && !isLoadingSession && (
        <div className="inactive-session-alert">
          <div className="alert-icon"><AppIcon name="alert" size={18} /></div>
          <div className="alert-content">
            <h4>No Active Session</h4>
            <p>
              Start a counter session before processing orders or calling tokens.
            </p>
          </div>
        </div>
      )}

      {/* 4. Filter Tabs & Search Controls */}
      <div className="staff-orders-controls">
        <div className="filter-tabs-row">
          {STATUS_FILTERS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={`filter-tab-btn ${activeFilter === tab.id ? 'active' : ''}`}
              aria-pressed={activeFilter === tab.id}
              onClick={() => setActiveFilter(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="search-box">
          <label className="sqms-sr-only" htmlFor="staff-order-search">Search orders</label>
          <input
            id="staff-order-search"
            type="text"
            className="form-input search-input"
            placeholder="Search tokens, orders or items..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          {searchQuery && (
            <button
              type="button"
              className="btn-clear-search"
              onClick={() => setSearchQuery('')}
            >
              &times;
            </button>
          )}
        </div>
      </div>

      {/* 5. Orders List / Feed */}
      {isLoadingOrders ? (
        <div className="loading-state">
          <div className="loading-spinner"></div>
          <p>Loading orders...</p>
        </div>
      ) : filteredOrders.length === 0 ? (
        <div className="empty-state-card staff-orders-empty" role="status" aria-live="polite">
          <span className="staff-orders-empty-icon" aria-hidden="true">⌕</span>
          <h3>{searchQuery ? 'No matching orders' : `No ${EMPTY_FILTER_LABELS[activeFilter] || 'matching'} orders`}</h3>
          <p>{searchQuery
            ? `No orders match “${searchQuery}”. Try a different token, order number or item name.`
            : activeFilter === 'ACTIVE'
              ? 'New orders will appear here when customers place them.'
              : `There are no ${EMPTY_FILTER_LABELS[activeFilter] || 'matching'} orders for this service session.`}</p>
        </div>
      ) : (
        <div className="orders-cards-container">
          {filteredOrders.map((order) => {
            const isUpdating = updatingOrderId === order.id;
            const isExpanded = expandedOrderId === order.id;

            return (
              <div
                key={order.id}
                className={`staff-order-card card-status-${(order.status || '').toLowerCase()}`}
              >
                {/* Card Header */}
                <div className="staff-order-header">
                  <div className="token-hero-badge-sm">
                    <span className="token-badge-label">TOKEN</span>
                    <span className="token-badge-num">{order.token_number}</span>
                  </div>

                  <div className="order-meta-col">
                    <span className="order-meta-num">Order {order.order_number}</span>
                    <span className="order-meta-time">
                      Placed: {order.placed_at ? new Date(order.placed_at).toLocaleTimeString() : '—'}
                    </span>
                  </div>

                  <div className="order-status-col">
                    <span
                      className={`order-status-badge badge-${(order.status || '').toLowerCase()}`}
                    >
                      {order.status}
                    </span>
                    <button
                      type="button"
                      className="btn-toggle-expand"
                      onClick={() => setExpandedOrderId(isExpanded ? null : order.id)}
                    >
                      {isExpanded ? 'Hide Details ▲' : 'Details ▼'}
                    </button>
                  </div>
                </div>

                {/* Items Summary */}
                <div className="staff-order-items-list">
                  {(order.items || []).map((item, idx) => (
                    <div key={idx} className="staff-order-item-row">
                      <div className="item-qty-name">
                        <span className="item-qty-pill">{item.quantity}x</span>
                        <span className="item-name-text">{item.item_name_snapshot}</span>
                      </div>
                      {item.notes && (
                        <div className="item-prep-note">
                          <span className="prep-note-icon"> </span>
                          <em>"{item.notes}"</em>
                        </div>
                      )}
                    </div>
                  ))}
                </div>

                {/* Special Instructions (Order-level) */}
                {order.special_instructions && (
                  <div className="special-instructions-alert">
                    <span className="special-inst-label">Special Instructions:</span>
                    <span>{order.special_instructions}</span>
                  </div>
                )}

                {/* Expandable Details Panel */}
                {isExpanded && (
                  <div className="staff-order-expanded-panel">
                    <div className="expanded-grid">
                      <div className="expanded-col">
                        <span className="expanded-label">Total Amount:</span>
                        <span className="expanded-val font-mono">₹{order.total_amount}</span>
                      </div>
                      <div className="expanded-col">
                        <span className="expanded-label">Session ID:</span>
                        <span className="expanded-val">Session {order.session_id}</span>
                      </div>
                      {order.ready_at && (
                        <div className="expanded-col">
                          <span className="expanded-label">Ready At:</span>
                          <span className="expanded-val">
                            {new Date(order.ready_at).toLocaleTimeString()}
                          </span>
                        </div>
                      )}
                      {order.completed_at && (
                        <div className="expanded-col">
                          <span className="expanded-label">Completed At:</span>
                          <span className="expanded-val">
                            {new Date(order.completed_at).toLocaleTimeString()}
                          </span>
                        </div>
                      )}
                      {order.cancelled_at && (
                        <div className="expanded-col">
                          <span className="expanded-label">Cancelled At:</span>
                          <span className="expanded-val">
                            {new Date(order.cancelled_at).toLocaleTimeString()}
                          </span>
                        </div>
                      )}
                      {order.cancellation_reason && (
                        <div className="expanded-col span-2">
                          <span className="expanded-label">Cancellation Reason:</span>
                          <span className="expanded-val text-danger">
                            {order.cancellation_reason}
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Action Buttons: Hidden for Cashiers, Shown for Operators & Managers */}
                <div className="staff-order-actions">
                  {isCashier ? (
                    <span className="cashier-readonly-note">
                        Cashier (view only)
                    </span>
                  ) : (
                    <>
                      {/* PENDING or PLACED -> IN_PREPARATION */}
                      {(order.status === 'PENDING' || order.status === 'PLACED') && (
                        <>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={isUpdating}
                            onClick={() => handleUpdateStatus(order, 'IN_PREPARATION')}
                          >
                            {isUpdating ? 'Updating...' : 'Start Preparation'}
                          </button>
                          <button
                            type="button"
                            className="btn btn-outline btn-sm text-danger"
                            disabled={isUpdating}
                            onClick={() => openCancelModal(order)}
                          >
                            Cancel Order
                          </button>
                        </>
                      )}

                      {/* IN_PREPARATION -> READY_FOR_PICKUP */}
                      {order.status === 'IN_PREPARATION' && (
                        <>
                          <button
                            type="button"
                            className="btn btn-accent btn-sm"
                            disabled={isUpdating}
                            onClick={() => handleUpdateStatus(order, 'READY_FOR_PICKUP')}
                          >
                            {isUpdating ? 'Updating...' : 'Mark Ready for Pickup ✓'}
                          </button>
                          <button
                            type="button"
                            className="btn btn-outline btn-sm text-danger"
                            disabled={isUpdating}
                            onClick={() => openCancelModal(order)}
                          >
                            Cancel Order
                          </button>
                        </>
                      )}

                      {/* READY_FOR_PICKUP -> COMPLETED */}
                      {order.status === 'READY_FOR_PICKUP' && (
                        <>
                          <button
                            type="button"
                            className="btn btn-success btn-sm"
                            disabled={isUpdating}
                            onClick={() => handleUpdateStatus(order, 'COMPLETED')}
                          >
                            {isUpdating ? 'Updating...' : 'Complete Order ✓'}
                          </button>
                          <button
                            type="button"
                            className="btn btn-outline btn-sm text-danger"
                            disabled={isUpdating}
                            onClick={() => openCancelModal(order)}
                          >
                            Cancel Order
                          </button>
                        </>
                      )}

                      {/* Terminal States: COMPLETED or CANCELLED */}
                      {order.status === 'COMPLETED' && (
                        <span className="terminal-note text-success">✓ Fulfilled & Picked Up</span>
                      )}
                      {order.status === 'CANCELLED' && (
                        <span className="terminal-note text-muted">✕ Cancelled</span>
                      )}
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* 6. Staff Cancellation Modal */}
      {cancellationTarget && canMutateOrders && (
        <ModalShell size="small" onClose={() => setCancellationTarget(null)} disableDismiss={isSubmittingCancellation} ariaLabelledBy="cancel-order-title">
          <div className="modal-header"><h3 id="cancel-order-title" className="modal-title">Cancel Order</h3></div>
          <div className="modal-body">
            <p className="modal-description">
              Cancel order {cancellationTarget.order_number} (token {cancellationTarget.token_number})? This cannot be undone. The customer will be notified.
            </p>

            <div className="modal-body-field">
              <label htmlFor="staff-cancellation-reason" className="field-label">
                Reason (optional):
              </label>
              <textarea
                id="staff-cancellation-reason"
                className="form-textarea"
                rows="3"
                maxLength={255}
                placeholder="e.g. Ingredients out of stock, customer requested in person..."
                value={cancellationReason}
                onChange={(e) => setCancellationReason(e.target.value)}
                disabled={isSubmittingCancellation}
              />
            </div>
          </div>
            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => setCancellationTarget(null)}
                disabled={isSubmittingCancellation}
              >
                Keep Order
              </button>
              <button
                type="button"
                className="btn btn-danger btn-sm"
                onClick={confirmCancel}
                disabled={isSubmittingCancellation}
              >
                {isSubmittingCancellation ? 'Cancelling...' : 'Confirm Cancellation'}
              </button>
            </div>
        </ModalShell>
      )}
    </div>
  );
}
