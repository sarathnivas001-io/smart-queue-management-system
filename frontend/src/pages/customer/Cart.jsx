/**
 * Cart & Order Review Page for SQMS.
 *
 * Route: /customer/cart
 *
 * Implements Stage 9.7:
 * - Scoped to single customer, single canteen, single counter, and active service session.
 * - Displays active order scope (canteen name/code, counter name/number, session name).
 * - Lists cart items with unit prices, quantity controls, per-item notes, and subtotals.
 * - Optional order-level special instructions.
 * - Order summary sidebar showing estimated total and price authority disclaimer.
 * - Clear cart with confirmation prompt.
 * - Atomic order submission calling POST /api/v1/canteens/:cId/counters/:cntId/sessions/:sId/orders
 *   with required Idempotency-Key header.
 * - Handles duplicate token allocation prevention via idempotency replay.
 * - Retains idempotency key and cart items on network or submission error for safe retry.
 * - On success, clears cart and navigates to /customer/orders/:orderId/confirmation.
 */

import React, { useState, useMemo } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import AppIcon from '../../components/AppIcon.jsx';
import { useCart } from '../../hooks/useCart.js';
import counterDisplayName from '../../utils/counterDisplayName.js';
import { orderService, generateIdempotencyKey } from '../../services/orderService.js';
import { getMenuItemDetails } from '../../services/menuService.js';

export default function Cart() {
  const navigate = useNavigate();
  const { token } = useAuth();
  const {
    items,
    scope,
    totalItems,
    estimatedTotal,
    updateQuantity,
    updateItemNotes,
    updateItemPrice,
    removeItem,
    clearCart,
  } = useCart();

  // Order instructions & idempotency state
  const [specialInstructions, setSpecialInstructions] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [priceNotice, setPriceNotice] = useState(null);
  const [showClearConfirm, setShowClearConfirm] = useState(false);

  // Preserve idempotency key across retries for the same order attempt
  const [idempotencyKey, setIdempotencyKey] = useState(() => generateIdempotencyKey());
  const [hasPendingRetry, setHasPendingRetry] = useState(false);

  // Handlers for cart modifications
  const handleQuantityChange = (menuItemId, newQty) => {
    updateQuantity(menuItemId, newQty);
    // When items change, regenerate idempotency key for new order payload fingerprint
    setIdempotencyKey(generateIdempotencyKey());
    setHasPendingRetry(false);
  };

  const handleRemove = (menuItemId) => {
    removeItem(menuItemId);
    setIdempotencyKey(generateIdempotencyKey());
    setHasPendingRetry(false);
  };

  const handleClearCart = () => {
    clearCart();
    setShowClearConfirm(false);
    setIdempotencyKey(generateIdempotencyKey());
    setHasPendingRetry(false);
  };

  // Submit Order to backend
  const handlePlaceOrder = async (e) => {
    e.preventDefault();

    if (items.length === 0 || !scope) {
      setSubmitError('Your cart is empty. Please add items before placing an order.');
      return;
    }

    setIsSubmitting(true);
    setSubmitError(null);

    // 1. Revalidate current menu items for availability and price accuracy
    // If hasPendingRetry is true, an ambiguous network disconnection occurred during an in-flight
    // order attempt. We must NOT block retry if an item became unavailable or price drifted,
    // because the order might already be committed in PostgreSQL under this idempotencyKey!
    if (scope?.canteenId && scope?.counterId && !priceNotice && !hasPendingRetry) {
      try {
        const uniqueItemIds = [...new Set(items.map((ci) => ci.menu_item_id))];
        const itemResults = await Promise.allSettled(
          uniqueItemIds.map((itemId) =>
            getMenuItemDetails(scope.canteenId, itemId, { token })
          )
        );

        const availableMap = new Map();
        let networkOrServerError = null;

        for (let i = 0; i < uniqueItemIds.length; i++) {
          const res = itemResults[i];
          const itemId = uniqueItemIds[i];
          if (res.status === 'fulfilled') {
            availableMap.set(itemId, res.value);
          } else {
            const err = res.reason;
            // Distinguish 404 (unavailable/missing) from network failure
            if (err?.status === 404) {
              availableMap.set(itemId, null); // explicitly unavailable
            } else if (err?.status === 403) {
              setSubmitError('Permission denied: Unable to access menu items for this canteen.');
              setIsSubmitting(false);
              return;
            } else {
              networkOrServerError = err?.message || 'Network connection error';
            }
          }
        }

        if (networkOrServerError && availableMap.size === 0) {
          setSubmitError(
            'Unable to verify menu items due to a connection issue. Please check your network and try again.'
          );
          setIsSubmitting(false);
          return;
        }

        let priceChanged = false;
        const priceChangeMessages = [];

        for (const ci of items) {
          if (!availableMap.has(ci.menu_item_id) && networkOrServerError) {
            // Network couldn't reach this specific item, do not falsely claim unavailable
            continue;
          }

          const serverItem = availableMap.get(ci.menu_item_id);
          if (!serverItem || !serverItem.is_available) {
            setSubmitError(
              `"${ci.name}" is unavailable. Remove it before checkout.`
            );
            setIsSubmitting(false);
            return;
          }

          if (serverItem.counter_id && serverItem.counter_id !== scope.counterId) {
            setSubmitError(
              `"${ci.name}" is no longer served at Counter ${scope.counterNumber || scope.counterId}.`
            );
            setIsSubmitting(false);
            return;
          }

          const serverPrice = Number(serverItem.price);
          if (Math.abs(serverPrice - ci.price) > 0.001) {
            priceChanged = true;
            priceChangeMessages.push(
              `"${ci.name}": ₹${ci.price.toFixed(2)} → ₹${serverPrice.toFixed(2)}`
            );
            updateItemPrice(ci.menu_item_id, serverPrice);
          }
        }

        if (priceChanged) {
          setPriceNotice(
            `Item prices have changed: ${priceChangeMessages.join(', ')}. The estimated total has been updated.`
          );
          setIsSubmitting(false);
          return;
        }
      } catch (fetchErr) {
        console.warn('Pre-order revalidation check skipped due to error:', fetchErr);
      }
    }

    try {
      const orderPayload = {
        items: items.map((item) => ({
          menu_item_id: item.menu_item_id,
          quantity: item.quantity,
          confirmed_unit_price: Number(item.price).toFixed(2),
          notes: item.notes || null,
        })),
        special_instructions: specialInstructions.trim() || null,
      };

      const createdOrder = await orderService.createOrder({
        canteenId: scope.canteenId,
        counterId: scope.counterId,
        sessionId: scope.sessionId,
        orderData: orderPayload,
        idempotencyKey,
        token,
      });

      // Clear the cart on confirmed successful submission
      clearCart();
      setHasPendingRetry(false);

      // Navigate to confirmation page passing the confirmed order object
      navigate(`/customer/orders/${createdOrder.id}/confirmation`, {
        state: { order: createdOrder },
        replace: true,
      });
    } catch (err) {
      const conflict = err?.data?.detail;
      if (
        err?.status === 409 &&
        ['PRICE_CHANGED', 'ITEM_UNAVAILABLE'].includes(conflict?.code) &&
        Array.isArray(conflict.items)
      ) {
        // A structured checkout conflict proves that no order/token was committed.
        // Show the current server proposal and require an explicit new submission.
        conflict.items.forEach((changedItem) => {
          const currentPrice = Number(changedItem.current_unit_price);
          if (Number.isFinite(currentPrice) && currentPrice >= 0) {
            updateItemPrice(changedItem.menu_item_id, currentPrice);
          }
        });
        const message = conflict.code === 'PRICE_CHANGED'
          ? 'An item price changed before checkout. Review the updated total and place the order again to reconfirm.'
          : 'An item is no longer available. Remove unavailable items before placing the order.';
        setPriceNotice(message);
        setHasPendingRetry(false);
        setIdempotencyKey(generateIdempotencyKey());
        setSubmitError(message);
      } else {
        // Ambiguous network failures retain the original key for safe idempotent retry.
        setHasPendingRetry(true);
        setSubmitError(
          err.message || 'Failed to submit order. Please check your connection and try again.'
        );
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  // Empty Cart State
  if (items.length === 0 || !scope) {
    return (
      <div className="portal-content sqms-customer-page sqms-cart-page">
        <div className="discovery-toolbar">
          <Link to="/customer" className="btn btn-subtle btn-sm">
            &larr; Back to Canteens
          </Link>
        </div>

        <div className="state-container" style={{ padding: '4rem 2rem' }}>
          <span className="state-icon"> </span>
          <h3 className="state-title">Your Cart is Empty</h3>
          <p className="state-desc" style={{ maxWidth: '440px', margin: '0.5rem auto 1.5rem' }}>
            Browse campus canteens and counters to select delicious food items and join the live queue.
          </p>
          <Link to="/customer" className="btn btn-primary">
            Explore Canteens
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="portal-content sqms-customer-page sqms-cart-page">
      {/* Top Breadcrumb Toolbar */}
      <div className="discovery-toolbar">
        <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
          <Link
            to={`/customer/canteens/${scope.canteenId}/counters/${scope.counterId}/menu`}
            className="btn btn-subtle btn-sm"
          >
            Back to menu
          </Link>
          <span className="text-muted text-xs">/ Review order</span>
        </div>

        <div>
          {!showClearConfirm ? (
            <button
              type="button"
              className="btn btn-subtle btn-sm"
              onClick={() => setShowClearConfirm(true)}
              disabled={isSubmitting}
            >
              Clear Cart
            </button>
          ) : (
            <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
              <span className="text-xs text-danger">Clear all items?</span>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                style={{ backgroundColor: 'var(--color-danger)', borderColor: 'var(--color-danger)' }}
                onClick={handleClearCart}
              >
                Yes, Clear
              </button>
              <button
                type="button"
                className="btn btn-subtle btn-sm"
                onClick={() => setShowClearConfirm(false)}
              >
                Cancel
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Scope Details Banner */}
      <div className="cart-scope-banner" style={{ marginBottom: '1.5rem' }}>
        <div className="cart-scope-info">
          <span style={{ fontSize: '1.25rem' }}> </span>
          <div>
            <div style={{ fontWeight: 700, color: 'var(--color-text-main)', fontSize: '1rem' }}>
              {scope.canteenName} &bull; Counter {scope.counterNumber} ({counterDisplayName({ counter_number: scope.counterNumber, name: scope.counterName }) || scope.counterName})
            </div>
            <div className="text-xs text-muted" style={{ marginTop: '0.2rem' }}>
              Session: <strong>{scope.sessionName}</strong>
            </div>
          </div>
        </div>
        <div style={{ marginLeft: 'auto' }}>
          <span
            className="status-pill healthy"
            style={{ fontSize: '0.75rem', padding: '0.25rem 0.6rem' }}
          >
            Active
          </span>
        </div>
      </div>

      {/* Submission Error Banner */}
      {submitError && (
        <div className="alert-notice alert-danger" style={{ marginBottom: '1.5rem' }} role="alert">
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.75rem' }}>
            <span> </span>
            <div>
              <strong>Order failed:</strong> {submitError}
              <div style={{ marginTop: '0.35rem', fontSize: '0.8rem' }}>
                Your cart is saved. You can retry safely.
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Price Update Notice Banner (Task 22) */}
      {priceNotice && (
        <div
          className="alert-notice"
          style={{
            marginBottom: '1.5rem',
            borderLeft: '4px solid #f59e0b',
            background: 'rgba(245, 158, 11, 0.08)',
            padding: '0.75rem 1rem',
            borderRadius: '4px',
          }}
          role="status"
        >
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.75rem' }}>
            <span> </span>
            <div style={{ flex: 1 }}>
              <strong style={{ color: '#d97706' }}>Price changed</strong>
              <div style={{ marginTop: '0.25rem', fontSize: '0.85rem' }}>{priceNotice}</div>
              <div style={{ marginTop: '0.25rem', fontSize: '0.8rem', color: 'var(--color-text-muted)' }}>
                Review the total, then select <strong>Place Order</strong> again.
              </div>
            </div>
            <button
              type="button"
              onClick={() => setPriceNotice(null)}
              className="btn btn-subtle btn-sm"
              style={{ padding: '0.2rem 0.5rem' }}
            >
              &times;
            </button>
          </div>
        </div>
      )}

      {/* Main Cart Grid: Items on Left, Order Summary on Right */}
      <div className="cart-layout">
        {/* Left Column: Cart Items List */}
        <div className="cart-items-container">
          <h3 style={{ margin: 0, fontSize: '1.15rem', color: 'var(--color-text-main)' }}>
            Order Items ({totalItems})
          </h3>

          {items.map((item) => {
            const lineTotal = (item.price * item.quantity).toFixed(2);
            return (
              <div key={item.menu_item_id} className="cart-item-card">
                {/* Item Thumbnail */}
                <div
                  style={{
                    width: '64px',
                    height: '64px',
                    borderRadius: 'var(--border-radius-sm)',
                    backgroundColor: 'rgba(15, 23, 42, 0.6)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    overflow: 'hidden',
                    flexShrink: 0,
                  }}
                >
                  {item.image_url ? (
                    <>
                    <img
                      src={item.image_url}
                      alt={item.name}
                      loading="lazy"
                      style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      onError={(e) => {
                        e.currentTarget.hidden = true;
                        const fallback = e.currentTarget.nextElementSibling;
                        if (fallback) fallback.hidden = false;
                      }}
                    />
                    <span className="sqms-food-placeholder" hidden aria-hidden="true">◉</span>
                    </>
                  ) : (
                    <span style={{ fontSize: '1.8rem' }}> </span>
                  )}
                </div>

                {/* Details & Preparation Notes */}
                <div className="cart-item-details">
                  <div className="cart-item-name">{item.name}</div>
                  <div className="cart-item-unit-price">
                    Unit price: ₹{item.price.toFixed(2)}
                  </div>

                  <input
                    type="text"
                    className="cart-item-notes-input"
              placeholder="Preparation notes..."
                    maxLength={255}
                    value={item.notes || ''}
                    onChange={(e) => updateItemNotes(item.menu_item_id, e.target.value)}
                    disabled={isSubmitting}
                  />
                </div>

                {/* Quantity Controls & Subtotal */}
                <div className="cart-item-controls">
                  <div className="quantity-control-group">
                    <button
                      type="button"
                      className="btn-quantity"
                      onClick={() => handleQuantityChange(item.menu_item_id, item.quantity - 1)}
                      disabled={isSubmitting}
                      title="Decrease quantity"
                      aria-label={`Decrease quantity of ${item.name}`}
                    >
                      -
                    </button>
                    <span className="quantity-value-display">{item.quantity}</span>
                    <button
                      type="button"
                      className="btn-quantity"
                      onClick={() => handleQuantityChange(item.menu_item_id, item.quantity + 1)}
                      disabled={isSubmitting || item.quantity >= 100}
                      title="Increase quantity"
                      aria-label={`Increase quantity of ${item.name}`}
                    >
                      +
                    </button>
                  </div>

                  <div className="cart-item-subtotal">₹{lineTotal}</div>

                  <button
                    type="button"
                    className="btn-remove-item"
                    onClick={() => handleRemove(item.menu_item_id)}
                    disabled={isSubmitting}
                    title="Remove item from cart"
                  >
                    <AppIcon name="trash" size={16} />
                  </button>
                </div>
              </div>
            );
          })}

          {/* Special Instructions Card */}
          <div
            style={{
              backgroundColor: 'var(--color-bg-card)',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--border-radius-md)',
              padding: '1.25rem',
            }}
          >
            <label
              htmlFor="special-instructions"
              style={{
                display: 'block',
                fontWeight: 600,
                fontSize: '0.9rem',
                color: 'var(--color-text-main)',
                marginBottom: '0.35rem',
              }}
            >
              Order Instructions (Optional)
            </label>
            <textarea
              id="special-instructions"
              className="search-input"
              style={{ width: '100%', minHeight: '75px', resize: 'vertical' }}
              placeholder="Instructions for counter staff..."
              maxLength={255}
              value={specialInstructions}
              onChange={(e) => setSpecialInstructions(e.target.value)}
              disabled={isSubmitting}
            />
            <div className="text-xs text-muted" style={{ textAlign: 'right', marginTop: '0.25rem' }}>
              {specialInstructions.length}/255 characters
            </div>
          </div>
        </div>

        {/* Right Column: Order Summary Card */}
        <div>
          <div className="cart-summary-card">
            <h4 className="cart-summary-title">Order Summary</h4>

            <div className="summary-line">
              <span>Total Quantity</span>
              <strong style={{ color: 'var(--color-text-main)' }}>
                {totalItems} {totalItems === 1 ? 'item' : 'items'}
              </strong>
            </div>

            <div className="summary-line">
              <span>Counter Destination</span>
              <span style={{ color: 'var(--color-text-main)', fontWeight: 600 }}>
                Counter {scope.counterNumber}
              </span>
            </div>

            <div className="summary-line">
              <span>Active Session</span>
              <span style={{ color: 'var(--color-text-main)' }}>{scope.sessionName}</span>
            </div>

            <div className="summary-total-line">
              <span>Estimated Total</span>
              <div className="summary-total-val">₹{estimatedTotal.toFixed(2)}</div>
            </div>

            <p
              className="text-xs text-muted"
              style={{
                margin: '0 0 1.25rem 0',
                lineHeight: 1.4,
                backgroundColor: 'rgba(15, 23, 42, 0.4)',
                padding: '0.65rem 0.85rem',
                borderRadius: 'var(--border-radius-sm)',
                border: '1px solid rgba(255, 255, 255, 0.05)',
              }}
            >
                <strong>Estimated total.</strong> Final prices are confirmed before your order is placed.
            </p>

            <button
              type="button"
              className="btn btn-primary"
              style={{ width: '100%', padding: '0.85rem 1rem', fontSize: '1rem', fontWeight: 700 }}
              disabled={isSubmitting || items.length === 0}
              onClick={handlePlaceOrder}
            >
              {isSubmitting ? (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.5rem' }}>
                  <span className="loading-spinner" style={{ width: '16px', height: '16px' }}></span>
                  Allocating Token...
                </span>
              ) : (
                'Place Order & Get Queue Token'
              )}
            </button>

            <div style={{ marginTop: '1rem', textAlign: 'center' }}>
              <Link
                to={`/customer/canteens/${scope.canteenId}/counters/${scope.counterId}/menu`}
                className="btn btn-subtle btn-sm"
                style={{ width: '100%' }}
              >
                + Add More Items
              </Link>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
