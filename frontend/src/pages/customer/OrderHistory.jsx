/**
 * Customer Order History Page for SQMS.
 *
 * Route: /customer/orders
 *
 * Implements Stage 9.8:
 * - Displays customer's orders fetched via GET /api/v1/orders/me.
 * - Deterministic newest-first ordering from backend.
 * - Client-side / server-side status filtering (All, Active, Ready, Completed, Cancelled).
 * - Pagination controls (page, size, total, pages).
 * - Live real-time status updates via WebSocket subscription (useOrderUpdates).
 * - Displays official order number, token number, items summary, totals, and timestamps.
 * - Clear navigation to individual order tracking view (/customer/orders/:orderId).
 */

import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { orderService } from '../../services/orderService.js';
import { useOrderUpdates } from '../../hooks/useOrderUpdates.js';
import { WS_STATUS } from '../../services/websocketService.js';

// Status filter options
const FILTER_OPTIONS = [
  { id: 'ALL', label: 'All Orders' },
  { id: 'ACTIVE', label: 'Active in Queue' },
  { id: 'READY_FOR_PICKUP', label: 'Ready for Pickup' },
  { id: 'COMPLETED', label: 'Completed' },
  { id: 'CANCELLED', label: 'Cancelled' },
];

export default function OrderHistory() {
  const navigate = useNavigate();
  const { token } = useAuth();

  const [orders, setOrders] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [size] = useState(10);
  const [selectedFilter, setSelectedFilter] = useState('ALL');

  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState(null);
  const ordersRequestIdRef = useRef(0);
  const reconnectControllerRef = useRef(null);

  // Fetch orders from backend
  const fetchOrders = useCallback(
    async (signal, { silent = false } = {}) => {
      const requestId = ++ordersRequestIdRef.current;
      if (!silent) {
        setIsLoading(true);
        setErrorMessage(null);
      }

      try {
        // If a specific backend status is selected (except ACTIVE or ALL), query with status
        const serverStatusParam =
          selectedFilter !== 'ALL' && selectedFilter !== 'ACTIVE' ? selectedFilter : undefined;

        const res = await orderService.listMyOrders({
          token,
          page,
          size,
          status: serverStatusParam,
          signal,
        });

        if (signal?.aborted || requestId !== ordersRequestIdRef.current) return;
        setOrders(res.items || []);
        setTotal(res.total || 0);
        setPages(res.pages || Math.ceil((res.total || 0) / size) || 1);
      } catch (err) {
        if (err.name === 'AbortError' || requestId !== ordersRequestIdRef.current) return;
        if (!silent) {
          setErrorMessage(
            err.message || 'Unable to load your order history. Please check your connection.'
          );
        }
      } finally {
        if (!silent && requestId === ordersRequestIdRef.current) setIsLoading(false);
      }
    },
    [token, page, size, selectedFilter]
  );

  useEffect(() => {
    const abortController = new AbortController();
    reconnectControllerRef.current = abortController;
    fetchOrders(abortController.signal);

    return () => {
      abortController.abort();
      if (reconnectControllerRef.current === abortController) {
        reconnectControllerRef.current = null;
      }
      ordersRequestIdRef.current++;
    };
  }, [fetchOrders]);

  useEffect(() => () => {
    reconnectControllerRef.current?.abort();
    ordersRequestIdRef.current++;
  }, []);

  const reconcileAfterReconnect = useCallback(() => {
    reconnectControllerRef.current?.abort();
    const controller = new AbortController();
    reconnectControllerRef.current = controller;
    return fetchOrders(controller.signal, { silent: true });
  }, [fetchOrders]);

  // Handle incoming WebSocket events in real time
  const handleWebSocketEvent = useCallback((event) => {
    if (!event || !event.type || !event.data) return;

    if (event.type === 'order.status_changed' || event.type === 'order.cancelled') {
      const { order_id, status } = event.data;
      setOrders((prevOrders) =>
        prevOrders.map((o) => (o.id === order_id ? { ...o, status } : o))
      );
    } else if (event.type === 'order.created') {
      // Re-fetch orders to include the newly placed order at top
      fetchOrders();
    }
  }, [fetchOrders]);

  const { connectionStatus } = useOrderUpdates({
    token,
    onEvent: handleWebSocketEvent,
    onReconnect: reconcileAfterReconnect,
    enabled: Boolean(token),
  });

  // Client-side filtering for 'ACTIVE' status (non-terminal states)
  const displayedOrders = useMemo(() => {
    if (selectedFilter === 'ACTIVE') {
      return orders.filter(
        (o) =>
          o.status === 'PENDING' ||
          o.status === 'PLACED' ||
          o.status === 'IN_PREPARATION' ||
          o.status === 'READY_FOR_PICKUP'
      );
    }
    return orders;
  }, [orders, selectedFilter]);

  // Helper for status badge styling
  const getStatusBadge = (status) => {
    switch (status) {
      case 'READY_FOR_PICKUP':
        return <span className="status-pill healthy">  Ready for Pickup</span>;
      case 'IN_PREPARATION':
        return (
          <span
            className="status-pill"
            style={{ backgroundColor: 'rgba(245, 158, 11, 0.2)', color: '#fbbf24', border: '1px solid rgba(245, 158, 11, 0.4)' }}
          >
              Preparing
          </span>
        );
      case 'PLACED':
      case 'PENDING':
        return (
          <span
            className="status-pill checking"
            style={{ backgroundColor: 'var(--sqms-info-bg)', border: '1px solid var(--sqms-info-border)', color: 'var(--sqms-info-text)' }}
          >
              In Queue
          </span>
        );
      case 'COMPLETED':
        return (
          <span
            className="status-pill"
            style={{ backgroundColor: 'rgba(148, 163, 184, 0.15)', color: '#94a3b8', border: '1px solid rgba(148, 163, 184, 0.3)' }}
          >
            ✓ Completed
          </span>
        );
      case 'CANCELLED':
        return (
          <span
            className="status-pill"
            style={{ backgroundColor: 'rgba(239, 68, 68, 0.15)', color: '#f87171', border: '1px solid rgba(239, 68, 68, 0.3)' }}
          >
            ✕ Cancelled
          </span>
        );
      default:
        return <span className="status-pill checking">{status}</span>;
    }
  };

  return (
    <div className="portal-content sqms-customer-page sqms-history-page">
      {/* Top Toolbar */}
      <div className="discovery-toolbar">
        <div>
          <h2 className="portal-content-title" style={{ margin: 0 }}>
            My Orders
          </h2>
          <p className="portal-content-subtitle" style={{ margin: '0.25rem 0 0' }}>
            Track active tokens, view serving numbers, and review your past orders.
          </p>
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
            onClick={() => fetchOrders()}
            disabled={isLoading}
          >
            {isLoading ? 'Refreshing...' : '↻ Refresh'}
          </button>
        </div>
      </div>

      {/* Filter Tabs */}
      <div className="category-filter-bar" role="group" aria-label="Filter orders by status">
        {FILTER_OPTIONS.map((f) => (
          <button
            key={f.id}
            type="button"
            aria-pressed={selectedFilter === f.id}
            className={`category-pill-btn ${selectedFilter === f.id ? 'active' : ''}`}
            onClick={() => {
              setSelectedFilter(f.id);
              setPage(1);
            }}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* Loading State */}
      {isLoading && (
        <div className="state-container">
          <div className="loading-spinner"></div>
          <p className="state-desc">Loading orders...</p>
        </div>
      )}

      {/* Error State */}
      {!isLoading && errorMessage && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">Unable to Load Orders</h4>
          <p className="state-desc">{errorMessage}</p>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => fetchOrders()}
          >
            Retry
          </button>
        </div>
      )}

      {/* Empty State */}
      {!isLoading && !errorMessage && displayedOrders.length === 0 && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">
            {selectedFilter !== 'ALL' ? 'No orders found' : 'No orders yet'}
          </h4>
          <p className="state-desc">
            {selectedFilter !== 'ALL'
              ? 'Try selecting "All Orders" to view your complete order history.'
              : 'You haven’t placed any orders yet. Discover campus canteens and join the queue.'}
          </p>
          {selectedFilter !== 'ALL' ? (
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => setSelectedFilter('ALL')}
            >
              Show All Orders
            </button>
          ) : (
            <Link to="/customer" className="btn btn-primary btn-sm">
              Explore Canteens
            </Link>
          )}
        </div>
      )}

      {/* Orders List */}
      {!isLoading && !errorMessage && displayedOrders.length > 0 && (
        <div className="orders-list">
          {displayedOrders.map((order) => {
            const placedDate = order.placed_at || order.created_at;
            const formattedDate = placedDate
              ? new Date(placedDate).toLocaleString([], {
                  month: 'short',
                  day: 'numeric',
                  year: 'numeric',
                  hour: '2-digit',
                  minute: '2-digit',
                })
              : '—';

            // Item summary snippet (e.g. "Masala Chai x 2, Samosa x 1")
            const itemsSummary = (order.items || [])
              .map((i) => `${i.item_name_snapshot} × ${i.quantity}`)
              .join(', ');

            const totalQuantity = (order.items || []).reduce(
              (sum, i) => sum + i.quantity,
              0
            );

            return (
              <div key={order.id} className="order-history-card">
                {/* Header: Order Number, Date, and Token Badge */}
                <div className="order-card-header">
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                      <span className="order-card-num">{order.order_number}</span>
                      {getStatusBadge(order.status)}
                    </div>
                    <div className="order-card-meta">
                      Placed on {formattedDate} &bull; Session {order.session_id}
                    </div>
                  </div>

                  <div className="order-card-token-pill">
                    <span style={{ fontSize: '0.75rem', textTransform: 'uppercase', color: 'var(--color-text-muted)' }}>
                      Token
                    </span>
                    <span>{order.token_number}</span>
                  </div>
                </div>

                {/* Body: Items Preview and Total */}
                <div className="order-card-body">
                  <div>
                    <div style={{ fontWeight: 600, fontSize: '0.9rem', color: 'var(--color-text-main)', marginBottom: '0.25rem' }}>
                      {totalQuantity} {totalQuantity === 1 ? 'item' : 'items'}
                    </div>
                    <div className="order-items-snippet">
                      {itemsSummary || 'Standard order items'}
                    </div>
                  </div>

                  <div style={{ textAlign: 'right' }}>
                    <span className="text-xs text-muted" style={{ display: 'block' }}>
                      Total Amount
                    </span>
                    <span className="order-card-amount">
                      ₹{parseFloat(order.total_amount).toFixed(2)}
                    </span>
                  </div>
                </div>

                {/* Footer: Action button */}
                <div className="order-card-footer">
                  <span className="text-xs text-muted">
                    {order.status === 'READY_FOR_PICKUP'
                      ? '  Pickup at the counter'
                      : order.status === 'IN_PREPARATION'
                      ? '  Preparing'
                      : order.status === 'PLACED' || order.status === 'PENDING'
                      ? '  Active in queue — awaiting preparation'
                      : 'Order complete'}
                  </span>

                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => navigate(`/customer/orders/${order.id}`, { state: { order } })}
                  >
                    Track Live Queue &amp; Order
                  </button>
                </div>
              </div>
            );
          })}

          {/* Pagination Controls */}
          {pages > 1 && (
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                paddingTop: '1rem',
              }}
            >
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={page <= 1 || isLoading}
              >
                &larr; Previous Page
              </button>

              <span className="text-xs text-muted">
                Page {page} of {pages} ({total} orders total)
              </span>

              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => setPage((p) => Math.min(pages, p + 1))}
                disabled={page >= pages || isLoading}
              >
                Next Page
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
