/**
 * Food Item Detail Page for SQMS.
 *
 * Route: /customer/canteens/:canteenId/counters/:counterId/menu/items/:itemId
 *
 * Implements Stage 9.6 & Stage 9.7:
 * - Fetches individual menu item profile via GET /api/v1/canteens/:canteenId/items/:itemId
 * - Preserves canteen and counter context.
 * - Displays food item name, price, description, category, and preparation time.
 * - Shows image if available or clean placeholder.
 * - Distinguishes between item availability and counter order acceptance status.
 * - Full Add to Cart controls with quantity adjustment and custom preparation notes.
 * - Scope mismatch warning with clear cart confirmation option.
 * - Clear navigation back to the counter menu and direct link to Cart.
 * - Graceful 404 and network error handling.
 */

import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useCart } from '../../hooks/useCart.js';
import { canteenService } from '../../services/canteenService.js';
import { menuService } from '../../services/menuService.js';
import counterDisplayName from '../../utils/counterDisplayName.js';

export default function MenuItemDetail() {
  const { canteenId, counterId, itemId } = useParams();
  const { token } = useAuth();
  const { items: cartItems, addItem, clearCart, totalItems } = useCart();

  const [item, setItem] = useState(null);
  const [canteen, setCanteen] = useState(null);
  const [counter, setCounter] = useState(null);
  const [category, setCategory] = useState(null);
  const [activeSession, setActiveSession] = useState(null);

  // Cart configuration state
  const [quantity, setQuantity] = useState(1);
  const [itemNotes, setItemNotes] = useState('');
  const [scopeConflict, setScopeConflict] = useState(null);
  const [successToast, setSuccessToast] = useState(false);

  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState(null);
  const [isNotFound, setIsNotFound] = useState(false);

  const fetchItemData = useCallback(async (signal) => {
    setIsLoading(true);
    setErrorMessage(null);
    setIsNotFound(false);

    try {
      // 1. Fetch item details, canteen, counters, and active session concurrently
      const [itemData, canteenData, counterPage, sessionData] = await Promise.all([
        menuService.getMenuItemDetails(canteenId, itemId, { token, signal }),
        canteenService.getCanteenDetails(canteenId, { token, signal }),
        canteenService.listCounters(canteenId, { token, signal }),
        canteenService.getActiveSession(canteenId, counterId, { token, signal }),
      ]);

      setItem(itemData);
      setCanteen(canteenData);
      setActiveSession(sessionData);

      const matchedCounter = (counterPage.items || []).find(
        (c) => String(c.id) === String(counterId)
      );
      setCounter(matchedCounter || null);

      // 2. Fetch category details for this item
      if (itemData.category_id) {
        try {
          const categoryData = await menuService.getCategoryDetails(
            canteenId,
            itemData.category_id,
            { token, signal }
          );
          setCategory(categoryData);
        } catch {
          setCategory(null);
        }
      }
    } catch (err) {
      if (err.name === 'AbortError') return;
      if (err.status === 404) {
        setIsNotFound(true);
        setErrorMessage('This item is unavailable.');
      } else {
        setErrorMessage(err.message || 'Failed to load food item details.');
      }
    } finally {
      setIsLoading(false);
    }
  }, [canteenId, counterId, itemId, token]);

  useEffect(() => {
    const abortController = new AbortController();
    fetchItemData(abortController.signal);

    return () => {
      abortController.abort();
    };
  }, [fetchItemData]);

  // Order acceptance: counter is active AND session exists and is ACTIVE
  const isCounterAcceptingOrders = Boolean(
    counter?.is_active && activeSession && activeSession.status === 'ACTIVE'
  );

  // Target cart scope
  const targetScope = useMemo(() => {
    if (!canteen || !counter || !activeSession) return null;
    return {
      canteenId: canteen.id,
      canteenName: canteen.name,
      counterId: counter.id,
      counterNumber: counter.counter_number,
      counterName: counter.name,
      sessionId: activeSession.id,
      sessionName: activeSession.name,
    };
  }, [canteen, counter, activeSession]);

  // Check if item is already in cart
  const currentCartEntry = useMemo(() => {
    if (!item) return null;
    return cartItems.find((ci) => ci.menu_item_id === item.id) || null;
  }, [cartItems, item]);

  // Handle Add to Cart
  const handleAddToCart = () => {
    if (!isCounterAcceptingOrders || !item?.is_available || !targetScope) return;

    const cartItemPayload = {
      menu_item_id: item.id,
      name: item.name,
      price: item.price,
      quantity,
      notes: itemNotes.trim() || null,
      image_url: item.image_url,
    };

    const res = addItem(cartItemPayload, targetScope);
    if (!res.success && res.reason === 'SCOPE_MISMATCH') {
      setScopeConflict({
        item: cartItemPayload,
        targetScope,
        currentScope: res.currentScope,
      });
    } else if (res.success) {
      setSuccessToast(true);
      setTimeout(() => setSuccessToast(false), 4000);
    }
  };

  // Handle Clear Cart and Add
  const handleConfirmClearAndAdd = () => {
    if (!scopeConflict) return;
    clearCart();
    addItem(scopeConflict.item, scopeConflict.targetScope);
    setScopeConflict(null);
    setSuccessToast(true);
    setTimeout(() => setSuccessToast(false), 4000);
  };

  const formattedPrice = item?.price ? `₹${parseFloat(item.price).toFixed(2)}` : '—';
  const estimatedLineTotal = item?.price
    ? `₹${(parseFloat(item.price) * quantity).toFixed(2)}`
    : '—';

  return (
    <div className="portal-content sqms-customer-page sqms-item-detail-page">
      {/* Top Navigation & Breadcrumbs */}
      <div className="discovery-toolbar">
        <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
          <Link
            to={`/customer/canteens/${canteenId}/counters/${counterId}/menu`}
            className="btn btn-subtle btn-sm"
          >
            &larr; Back to menu
          </Link>
          <Link
            to={`/customer/canteens/${canteenId}`}
            className="text-muted text-xs"
          >
            / {canteen?.name || 'Canteen'} Counters
          </Link>
        </div>

        <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
          {totalItems > 0 && (
            <Link to="/customer/cart" className="btn btn-primary btn-sm">
                View Cart ({totalItems})
            </Link>
          )}
          <button
            onClick={() => fetchItemData()}
            className="btn btn-outline btn-sm"
            disabled={isLoading}
          >
            {isLoading ? 'Refreshing...' : '↻ Refresh Details'}
          </button>
        </div>
      </div>

      {/* Scope Mismatch Warning Banner */}
      {scopeConflict && (
        <div className="scope-mismatch-banner" role="alert">
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.75rem' }}>
            <span style={{ fontSize: '1.25rem' }}> </span>
            <div style={{ flex: 1 }}>
              <strong style={{ display: 'block', marginBottom: '0.25rem' }}>
                Cart contains items from another counter or canteen
              </strong>
              <p style={{ margin: 0, fontSize: '0.875rem' }}>
                Your cart has items from{' '}
                <strong>{scopeConflict.currentScope?.canteenName || 'another canteen'}</strong> &bull;{' '}
                <strong>Counter {scopeConflict.currentScope?.counterNumber || ''}</strong>.
                Orders can only be placed from a single counter and active session at a time.
              </p>
              <div className="scope-mismatch-actions">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={handleConfirmClearAndAdd}
                >
                  Clear Cart &amp; Add &ldquo;{scopeConflict.item.name}&rdquo;
                </button>
                <button
                  type="button"
                  className="btn btn-subtle btn-sm"
                  onClick={() => setScopeConflict(null)}
                >
                  Keep Existing Cart
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Success Feedback Toast */}
      {successToast && (
        <div
          className="alert-notice alert-success"
          style={{
            marginBottom: '1.25rem',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
          }}
        >
          <span>
              <strong>Added to Cart!</strong> ({quantity} &times; {item?.name})
          </span>
          <Link
            to="/customer/cart"
            className="btn btn-sm"
            style={{
              backgroundColor: '#10b981',
              color: '#ffffff',
              fontWeight: 700,
              padding: '0.25rem 0.75rem',
            }}
          >
            Go to Cart
          </Link>
        </div>
      )}

      {/* Loading State */}
      {isLoading && (
        <div className="state-container">
          <div className="loading-spinner"></div>
          <p className="state-desc">Loading item...</p>
        </div>
      )}

      {/* 404 Not Found State */}
      {!isLoading && isNotFound && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">Item unavailable</h4>
          <p className="state-desc">
            The requested food item does not exist or has been marked unavailable by canteen staff.
          </p>
          <Link
            to={`/customer/canteens/${canteenId}/counters/${counterId}/menu`}
            className="btn btn-primary btn-sm"
          >
            Return to Counter Menu
          </Link>
        </div>
      )}

      {/* Error State with Retry */}
      {!isLoading && !isNotFound && errorMessage && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">Unable to Load Food Item</h4>
          <p className="state-desc">{errorMessage}</p>
          <button
            onClick={() => fetchItemData()}
            className="btn btn-primary btn-sm"
          >
            Retry Loading
          </button>
        </div>
      )}

      {/* Item Details Layout */}
      {!isLoading && !errorMessage && item && (
        <>
          <div className="item-detail-layout">
            {/* Left Media Column */}
            <div className="item-detail-media">
              {item.image_url ? (
                <>
                <img
                  src={item.image_url}
                  alt={item.name}
                  loading="eager"
                  decoding="async"
                  onError={(e) => {
                    e.currentTarget.hidden = true;
                    const fallback = e.currentTarget.nextElementSibling;
                    if (fallback) fallback.hidden = false;
                  }}
                />
                <span className="item-detail-placeholder" hidden aria-hidden="true">◉</span>
                </>
              ) : (
                <span className="item-detail-placeholder"> </span>
              )}
            </div>

            {/* Right Information Column */}
            <div className="item-detail-info">
              <div className="item-detail-header">
                <div>
                  <h2 className="item-detail-name">{item.name}</h2>
                  <div className="item-detail-tags" style={{ marginTop: '0.5rem' }}>
                    <span className="canteen-code-pill">
                      {category?.name || 'General Category'}
                    </span>
                    <span
                      className={`status-pill ${
                        item.is_available ? 'healthy' : 'checking'
                      }`}
                    >
                      {item.is_available ? 'Item Available' : 'Item Unavailable'}
                    </span>
                    {currentCartEntry && (
                      <span
                        className="status-pill healthy"
                        style={{ backgroundColor: 'var(--sqms-info-bg)', border: '1px solid var(--sqms-info-border)', color: 'var(--sqms-info-text)' }}
                      >
                          {currentCartEntry.quantity} in Cart
                      </span>
                    )}
                  </div>
                </div>
                <div className="item-detail-price">{formattedPrice}</div>
              </div>

              {/* Counter Operational Notice */}
              <div
                className={`alert-notice ${
                  isCounterAcceptingOrders ? 'alert-success' : 'alert-danger'
                }`}
                style={{ margin: 0 }}
              >
                {isCounterAcceptingOrders ? (
                  <span>
                    Orders are open at this counter.
                  </span>
                ) : (
                  <span>
                    Orders are closed at this counter. You can still view this item.
                  </span>
                )}
              </div>

              {/* Description */}
              <div>
                <h4 className="section-title" style={{ fontSize: '1rem', marginBottom: '0.4rem' }}>
                  Description &amp; Preparation
                </h4>
                <p className="item-detail-desc">
                  {item.description || 'No detailed description provided for this item.'}
                </p>
              </div>

              {/* Meta Specifications Grid */}
              <div className="item-detail-meta-box">
                <div className="item-meta-entry">
                  <span className="item-meta-label">Counter</span>
                  <span className="item-meta-val">
                    Counter {counter?.counter_number || counterId} &bull;{' '}
                    {counterDisplayName(counter) || counter?.name || 'Main Counter'}
                  </span>
                </div>

                <div className="item-meta-entry">
                  <span className="item-meta-label">Campus Canteen</span>
                  <span className="item-meta-val">
                    {canteen?.name} ({canteen?.code})
                  </span>
                </div>

                <div className="item-meta-entry">
                  <span className="item-meta-label">Est. Prep Time</span>
                  <span className="item-meta-val">
                    {item.preparation_time_minutes
                      ? `${item.preparation_time_minutes} minutes`
                      : 'Freshly prepared'}
                  </span>
                </div>

                <div className="item-meta-entry">
                  <span className="item-meta-label">Item Catalog ID</span>
                  <span className="item-meta-val">{item.id}</span>
                </div>
              </div>

              {/* Add to Cart Controls Section */}
              <div
                style={{
                  backgroundColor: 'rgba(15, 23, 42, 0.5)',
                  border: '1px solid var(--color-border)',
                  borderRadius: 'var(--border-radius-md)',
                  padding: '1.25rem',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '1rem',
                }}
              >
                <h4 style={{ margin: 0, fontSize: '0.95rem', color: 'var(--color-text-main)' }}>
                  Add to Your Order
                </h4>

                {/* Quantity & Line Total */}
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    flexWrap: 'wrap',
                    gap: '1rem',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                    <span className="text-sm text-muted">Quantity:</span>
                    <div className="quantity-control-group">
                      <button
                        type="button"
                        className="btn-quantity"
                        onClick={() => setQuantity((q) => Math.max(1, q - 1))}
                        disabled={quantity <= 1 || !item.is_available || !isCounterAcceptingOrders}
                        aria-label="Decrease quantity"
                      >
                        -
                      </button>
                      <span className="quantity-value-display">{quantity}</span>
                      <button
                        type="button"
                        className="btn-quantity"
                        onClick={() => setQuantity((q) => Math.min(100, q + 1))}
                        disabled={quantity >= 100 || !item.is_available || !isCounterAcceptingOrders}
                        aria-label="Increase quantity"
                      >
                        +
                      </button>
                    </div>
                  </div>

                  <div style={{ textAlign: 'right' }}>
                    <span className="text-xs text-muted" style={{ display: 'block' }}>
                      Estimated Subtotal
                    </span>
                    <strong style={{ fontSize: '1.2rem', color: 'var(--color-primary)' }}>
                      {estimatedLineTotal}
                    </strong>
                  </div>
                </div>

                {/* Optional Preparation Notes */}
                <div>
                  <label
                    htmlFor="item-notes"
                    className="text-xs text-muted"
                    style={{ display: 'block', marginBottom: '0.35rem' }}
                  >
                    Special Notes for this item (Optional, max 255 chars):
                  </label>
                  <input
                    id="item-notes"
                    type="text"
                    className="cart-item-notes-input"
                    placeholder="Special instructions..."
                    maxLength={255}
                    value={itemNotes}
                    onChange={(e) => setItemNotes(e.target.value)}
                    disabled={!item.is_available || !isCounterAcceptingOrders}
                  />
                </div>

                {/* Add to Cart Button */}
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ width: '100%', padding: '0.75rem' }}
                  disabled={!item.is_available || !isCounterAcceptingOrders}
                  onClick={handleAddToCart}
                >
                  {!item.is_available
                    ? 'Item Unavailable'
                    : !isCounterAcceptingOrders
                    ? 'Counter Closed for Orders'
                    : currentCartEntry
                    ? `Update Cart (+${quantity} More)`
                    : `+ Add ${quantity} to Cart`}
                </button>
              </div>

              {/* Back to Menu Link */}
              <div style={{ paddingTop: '0.5rem' }}>
                <Link
                  to={`/customer/canteens/${canteenId}/counters/${counterId}/menu`}
                  className="btn btn-outline btn-sm"
                >
                  &larr; Back to Counter Menu
                </Link>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
