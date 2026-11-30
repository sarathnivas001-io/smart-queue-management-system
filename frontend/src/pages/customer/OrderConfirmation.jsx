/**
 * Order Confirmation & Queue Token Page for SQMS.
 *
 * Route: /customer/orders/:orderId/confirmation
 *
 * Implements Stage 9.7:
 * - Displays confirmed queue token allocated atomically by backend.
 * - Displays official order number, status, creation time, and counter scope.
 * - Displays snapshotted items breakdown with authoritative backend total.
 * - Recognizes idempotent replay notice if order submission was replayed.
 * - Graceful fallback to fetch order details via GET /api/v1/orders/:orderId if page is reloaded.
 * - Clear navigation back to customer dashboard and order history.
 */

import React, { useState, useEffect } from 'react';
import { useParams, useLocation, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { orderService } from '../../services/orderService.js';
import { formatOrderItemAmounts } from '../../utils/orderItemAmounts.js';

export default function OrderConfirmation() {
  const { orderId } = useParams();
  const location = useLocation();
  const { token } = useAuth();

  // If order was passed in navigation state from Cart.jsx, use it initially
  const [order, setOrder] = useState(() => location.state?.order || null);
  const [isLoading, setIsLoading] = useState(!order);
  const [errorMessage, setErrorMessage] = useState(null);

  useEffect(() => {
    // If order is already present from navigation state and matches orderId, no need to refetch
    if (order && String(order.id) === String(orderId)) {
      setIsLoading(false);
      return;
    }

    const abortController = new AbortController();

    async function loadOrder() {
      setIsLoading(true);
      setErrorMessage(null);

      try {
        const fetchedOrder = await orderService.getOrderDetails(orderId, {
          token,
          signal: abortController.signal,
        });
        setOrder(fetchedOrder);
      } catch (err) {
        if (err.name === 'AbortError') return;
        setErrorMessage(
          err.message || 'Unable to retrieve order details. Please verify your connection.'
        );
      } finally {
        setIsLoading(false);
      }
    }

    loadOrder();

    return () => {
      abortController.abort();
    };
  }, [orderId, order, token]);

  return (
    <div className="portal-content">
      {/* Top Toolbar */}
      <div className="discovery-toolbar">
        <Link to="/customer" className="btn btn-subtle btn-sm">
          &larr; Back to Campus Canteens
        </Link>
        <Link to="/customer/orders" className="btn btn-outline btn-sm">
          View All Orders
        </Link>
      </div>

      {/* Loading State */}
      {isLoading && (
        <div className="state-container">
          <div className="loading-spinner"></div>
          <p className="state-desc">Loading order confirmation and allocated queue token...</p>
        </div>
      )}

      {/* Error State */}
      {!isLoading && errorMessage && (
        <div className="state-container">
          <span className="state-icon">⚠️</span>
          <h4 className="state-title">Unable to Find Order</h4>
          <p className="state-desc">{errorMessage}</p>
          <Link to="/customer" className="btn btn-primary btn-sm">
            Return to Dashboard
          </Link>
        </div>
      )}

      {/* Confirmed Order Hero Display */}
      {!isLoading && !errorMessage && order && (
        <div className="confirmation-container">
          {/* Hero Card */}
          <div className="confirmation-hero-card">
            <span style={{ fontSize: '2.5rem' }}>🎉</span>
            <h2 style={{ fontSize: '1.75rem', fontWeight: 800, margin: '0.5rem 0' }}>
              Order Confirmed!
            </h2>
            <p className="text-muted" style={{ margin: 0, fontSize: '0.95rem' }}>
              Your order has been placed successfully and queued for fulfillment.
            </p>

            {/* Replay Notice (if idempotent submission was replayed) */}
            {order.is_replayed && (
              <div
                style={{
                  display: 'inline-block',
                  marginTop: '0.75rem',
                  padding: '0.3rem 0.8rem',
                  borderRadius: '20px',
                  backgroundColor: 'rgba(56, 189, 248, 0.15)',
                  border: '1px solid rgba(56, 189, 248, 0.3)',
                  color: '#38bdf8',
                  fontSize: '0.75rem',
                  fontWeight: 600,
                }}
              >
                ℹ️ Idempotent Submission: Original order retrieved without duplicate token.
              </div>
            )}

            {/* Queue Token Hero Badge */}
            <div className="token-hero-badge">
              <span className="token-hero-label">Your Allocated Queue Token</span>
              <span className="token-hero-number">#{order.token_number}</span>
            </div>

            {/* Official Order Identification */}
            <div className="confirmation-order-num">
              Order Number: <strong>{order.order_number}</strong>
            </div>

            <div style={{ marginTop: '0.75rem', display: 'flex', justifyContent: 'center', gap: '0.5rem' }}>
              <span className="status-pill healthy" style={{ textTransform: 'uppercase' }}>
                Status: {order.status}
              </span>
              <span className="canteen-code-pill">
                Counter #{order.counter_id}
              </span>
            </div>
          </div>

          {/* Snapshotted Items Breakdown Card */}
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
              Order Summary &amp; Bill Breakdown
            </h4>

            {order.items && order.items.length > 0 ? (
              order.items.map((item) => {
                const amounts = formatOrderItemAmounts(item);
                return (
                  <div key={item.id} className="confirmation-item-row">
                    <div>
                      <div style={{ fontWeight: 600, color: 'var(--color-text-main)' }}>
                        {item.item_name_snapshot} &times; {item.quantity}
                      </div>
                      <div className="text-xs text-muted">
                        ₹{amounts.unitPrice} each
                        {item.notes && <span> &bull; Note: &ldquo;{item.notes}&rdquo;</span>}
                      </div>
                    </div>
                    <div style={{ fontWeight: 700, color: 'var(--color-text-main)' }}>
                      ₹{amounts.subtotal}
                    </div>
                  </div>
                );
              })
            ) : (
              <p className="text-muted text-sm">No item line snapshots recorded.</p>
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

            {/* Total Line (Authoritative Backend Amount) */}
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

            <div
              className="text-xs text-muted"
              style={{ marginTop: '0.5rem', textAlign: 'right' }}
            >
              Placed on {new Date(order.created_at).toLocaleString()}
            </div>
          </div>

          {/* Action Navigation */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
            <Link
              to={`/customer/orders/${order.id}`}
              state={{ order }}
              className="btn btn-primary btn-lg"
              style={{ textAlign: 'center', width: '100%' }}
            >
              Track Live Order &amp; Queue Status &rarr;
            </Link>

            <div style={{ display: 'flex', gap: '1rem', justifyContent: 'center' }}>
              <Link to="/customer" className="btn btn-outline" style={{ flex: 1, textAlign: 'center' }}>
                &larr; Browse Canteens
              </Link>
              <Link
                to="/customer/orders"
                className="btn btn-subtle"
                style={{ flex: 1, textAlign: 'center' }}
              >
                View Order History
              </Link>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
