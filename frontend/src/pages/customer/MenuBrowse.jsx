/**
 * Customer Menu Browsing Page for SQMS.
 *
 * Route: /customer/canteens/:canteenId/counters/:counterId/menu
 *
 * Implements Stage 9.6 & Stage 9.7:
 * - Scoped to selected canteen and counter context.
 * - Displays canteen and counter names.
 * - Displays counter order-acceptance notice (independent of item availability).
 * - Fetches menu categories and menu items using real backend endpoints.
 * - Category filter bar with "All Items" option.
 * - Client-side search filtering by item name or description.
 * - Responsive card grid showing price, description, category, and availability.
 * - Add to Cart integration with scope enforcement (single canteen, counter, session).
 * - Scope mismatch warning with clear cart confirmation option.
 * - Sticky/floating cart status bar linking to /customer/cart.
 * - Handles loading, empty, and backend error states with retry capabilities.
 */

import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useCart } from '../../hooks/useCart.js';
import { canteenService } from '../../services/canteenService.js';
import { menuService } from '../../services/menuService.js';
import counterDisplayName from '../../utils/counterDisplayName.js';

export default function MenuBrowse() {
  const { canteenId, counterId } = useParams();
  const { token } = useAuth();
  const { items: cartItems, addItem, clearCart, totalItems, estimatedTotal } = useCart();

  const [canteen, setCanteen] = useState(null);
  const [counter, setCounter] = useState(null);
  const [activeSession, setActiveSession] = useState(null);
  const [categories, setCategories] = useState([]);
  const [menuItems, setMenuItems] = useState([]);
  const [selectedCategoryId, setSelectedCategoryId] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');

  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState(null);

  // Scope mismatch confirmation dialog state
  const [scopeConflict, setScopeConflict] = useState(null);

  const fetchMenuData = useCallback(async (signal) => {
    setIsLoading(true);
    setErrorMessage(null);

    try {
      // 1. Fetch canteen details, counter list, active session, categories, and menu items concurrently
      const [canteenData, counterPage, sessionData, categoryPage, itemsPage] = await Promise.all([
        canteenService.getCanteenDetails(canteenId, { token, signal }),
        canteenService.listCounters(canteenId, { token, signal }),
        canteenService.getActiveSession(canteenId, counterId, { token, signal }),
        menuService.listCategories(canteenId, { token, size: 100, signal }),
        menuService.listMenuItems(canteenId, {
          token,
          counterId,
          categoryId: selectedCategoryId || undefined,
          size: 100,
          signal,
        }),
      ]);

      setCanteen(canteenData);

      // Find the specific counter
      const matchedCounter = (counterPage.items || []).find(
        (c) => String(c.id) === String(counterId)
      );
      setCounter(matchedCounter || null);

      setActiveSession(sessionData);
      setCategories(categoryPage.items || []);
      setMenuItems(itemsPage.items || []);
    } catch (err) {
      if (err.name === 'AbortError') return;
      setErrorMessage(
        err.message || 'Could not load the menu. Try again.'
      );
    } finally {
      setIsLoading(false);
    }
  }, [canteenId, counterId, selectedCategoryId, token]);

  useEffect(() => {
    const abortController = new AbortController();
    fetchMenuData(abortController.signal);

    return () => {
      abortController.abort();
    };
  }, [fetchMenuData]);

  // Order acceptance check: counter is active AND session exists and is ACTIVE
  const isAcceptingOrders = Boolean(
    counter?.is_active && activeSession && activeSession.status === 'ACTIVE'
  );

  // Target cart scope for this menu page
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

  // Map categoryId to category name
  const categoryMap = useMemo(() => {
    const map = new Map();
    for (const cat of categories) {
      map.set(cat.id, cat.name);
    }
    return map;
  }, [categories]);

  // Map of menuItemId -> quantity currently in cart
  const cartItemCounts = useMemo(() => {
    const map = new Map();
    for (const ci of cartItems) {
      map.set(ci.menu_item_id, ci.quantity);
    }
    return map;
  }, [cartItems]);

  // Client-side search filtering by item name or description
  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return menuItems;

    return menuItems.filter(
      (item) =>
        item.name.toLowerCase().includes(q) ||
        (item.description && item.description.toLowerCase().includes(q))
    );
  }, [menuItems, searchQuery]);

  // Handle Add to Cart action
  const handleAddToCart = (item) => {
    if (!isAcceptingOrders || !item.is_available || !targetScope) return;

    const cartItemPayload = {
      menu_item_id: item.id,
      name: item.name,
      price: item.price,
      quantity: 1,
      image_url: item.image_url,
    };

    const res = addItem(cartItemPayload, targetScope);
    if (!res.success && res.reason === 'SCOPE_MISMATCH') {
      setScopeConflict({
        item: cartItemPayload,
        targetScope,
        currentScope: res.currentScope,
      });
    }
  };

  // Handle Clear & Add for Scope Mismatch
  const handleConfirmClearAndAdd = () => {
    if (!scopeConflict) return;
    clearCart();
    addItem(scopeConflict.item, scopeConflict.targetScope);
    setScopeConflict(null);
  };

  return (
    <div className="portal-content sqms-customer-page sqms-menu-page" style={{ paddingBottom: totalItems > 0 ? '5rem' : '2rem' }}>
      {/* Navigation Breadcrumb */}
      <div className="discovery-toolbar">
        <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
          <Link
            to={`/customer/canteens/${canteenId}`}
            className="btn btn-subtle btn-sm"
          >
            &larr; Back to {canteen?.name || 'Canteen'} Counters
          </Link>
          <Link to="/customer" className="text-muted text-xs">
            / All Canteens
          </Link>
        </div>

        <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
          {totalItems > 0 && (
            <Link to="/customer/cart" className="btn btn-primary btn-sm">
                View Cart ({totalItems})
            </Link>
          )}
          <button
            onClick={() => fetchMenuData()}
            className="btn btn-outline btn-sm"
            disabled={isLoading}
          >
            {isLoading ? 'Refreshing...' : '↻ Refresh Menu'}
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

      {/* Loading State */}
      {isLoading && (
        <div className="state-container">
          <div className="loading-spinner"></div>
          <p className="state-desc">Loading menu...</p>
        </div>
      )}

      {/* Error State with Retry */}
      {!isLoading && errorMessage && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">Unable to Load Menu</h4>
          <p className="state-desc">{errorMessage}</p>
          <button
            onClick={() => fetchMenuData()}
            className="btn btn-primary btn-sm"
          >
            Retry
          </button>
        </div>
      )}

      {/* Main Menu View */}
      {!isLoading && !errorMessage && (
        <>
          {/* Header Banner */}
          <div className="canteen-detail-banner" style={{ marginBottom: '1.5rem' }}>
            <div className="canteen-banner-top">
              <div className="canteen-banner-info">
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                  <h2 className="canteen-banner-title">
                    {counterDisplayName(counter) || `Counter ${counterId}`} Menu
                  </h2>
                  <span className="counter-number-badge">
                    Counter {counter?.counter_number || counterId}
                  </span>
                </div>
                <div className="canteen-banner-chips">
                  <span className="canteen-meta-item">
                      {canteen?.name} ({canteen?.code})
                  </span>
                  <span className="canteen-meta-item">
                      {canteen?.location || 'Campus Location'}
                  </span>
                  <span
                    className={`order-acceptance-badge ${
                      isAcceptingOrders ? 'accepting' : 'closed'
                    }`}
                  >
                    {isAcceptingOrders
                      ? 'Accepting orders'
                      : 'Closed for orders'}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* Counter Order Acceptance Notice */}
          {!isAcceptingOrders && (
            <div className="alert-notice alert-danger" style={{ marginBottom: '1.5rem' }}>
              Orders are closed at this counter{activeSession ? ` (${activeSession.status.toLowerCase()} session)` : ' (no active session)'}. You can still browse the menu.
            </div>
          )}

          {/* Category Filter Pills & Search */}
          <div className="discovery-toolbar">
            <div className="category-filter-bar">
              <button
                type="button"
                aria-pressed={selectedCategoryId === null}
                className={`category-pill-btn ${selectedCategoryId === null ? 'active' : ''}`}
                onClick={() => setSelectedCategoryId(null)}
              >
                All Items
              </button>
              {categories.map((cat) => (
                <button
                  key={cat.id}
                  type="button"
                  aria-pressed={selectedCategoryId === cat.id}
                  className={`category-pill-btn ${
                    selectedCategoryId === cat.id ? 'active' : ''
                  }`}
                  onClick={() => setSelectedCategoryId(cat.id)}
                >
                  {cat.name}
                </button>
              ))}
            </div>

            <div className="search-input-wrapper">
              <span className="search-icon"> </span>
              <input
                type="text"
                className="search-input"
                aria-label="Search menu items"
                placeholder="Search menu items..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
          </div>

          {/* Empty Menu State */}
          {menuItems.length === 0 ? (
            <div className="state-container">
              <span className="state-icon"> </span>
              <h4 className="state-title">No Menu Items Available</h4>
              <p className="state-desc">
                {selectedCategoryId
                  ? 'No items found in this category for this counter.'
                  : 'No menu items are available at this counter.'}
              </p>
              {selectedCategoryId && (
                <button
                  onClick={() => setSelectedCategoryId(null)}
                  className="btn btn-outline btn-sm"
                >
                  Show All Categories
                </button>
              )}
            </div>
          ) : filteredItems.length === 0 ? (
            /* Empty Search Results */
            <div className="state-container">
              <span className="state-icon"> </span>
              <h4 className="state-title">No items found</h4>
              <p className="state-desc">
                No items matched your search &ldquo;{searchQuery}&rdquo;.
              </p>
              <button
                onClick={() => setSearchQuery('')}
                className="btn btn-subtle btn-sm"
              >
                Clear Search Filter
              </button>
            </div>
          ) : (
            /* Menu Items Grid */
            <div className="menu-grid">
              {filteredItems.map((item) => {
                const categoryName = categoryMap.get(item.category_id) || 'General';
                const formattedPrice = `₹${parseFloat(item.price).toFixed(2)}`;
                const inCartQty = cartItemCounts.get(item.id) || 0;

                return (
                  <div key={item.id} className="menu-card">
                    {/* Media Thumbnail */}
                    <div className="menu-card-image-box">
                      {item.image_url ? (
                        <>
                        <img
                          src={item.image_url}
                          alt={item.name}
                          className="menu-card-img"
                          loading="lazy"
                          decoding="async"
                          onError={(e) => {
                            e.currentTarget.hidden = true;
                            const fallback = e.currentTarget.nextElementSibling;
                            if (fallback) fallback.hidden = false;
                          }}
                        />
                        <span className="menu-card-placeholder-icon" hidden aria-hidden="true">◉</span>
                        </>
                      ) : (
                        <span className="menu-card-placeholder-icon"> </span>
                      )}
                    </div>

                    {/* Content */}
                    <div className="menu-card-content">
                      <div className="menu-card-top-row">
                        <h4 className="menu-item-title">{item.name}</h4>
                        <span className="menu-item-price">{formattedPrice}</span>
                      </div>

                      <div className="menu-item-category-tag">{categoryName}</div>

                      {item.description && (
                        <p className="menu-item-desc">{item.description}</p>
                      )}

                      <div className="menu-item-meta-row">
                        {item.preparation_time_minutes ? (
                          <span>  {item.preparation_time_minutes} mins prep</span>
                        ) : (
                          <span>  Freshly prepared</span>
                        )}
                        <span
                          className={`status-pill ${
                            item.is_available ? 'healthy' : 'checking'
                          }`}
                          style={{ fontSize: '0.675rem', padding: '0.15rem 0.45rem' }}
                        >
                          {item.is_available ? 'Available' : 'Unavailable'}
                        </span>
                      </div>
                    </div>

                    {/* Footer with Details and Add to Cart Actions */}
                    <div
                      className="menu-card-footer"
                      style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          width: '100%',
                        }}
                      >
                        <Link
                          to={`/customer/canteens/${canteenId}/counters/${counterId}/menu/items/${item.id}`}
                          className="btn btn-subtle btn-sm"
                          style={{ fontSize: '0.75rem', padding: '0.2rem 0.5rem' }}
                        >
                          Details
                        </Link>
                      </div>

                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        style={{ width: '100%' }}
                        disabled={!item.is_available || !isAcceptingOrders}
                        onClick={() => handleAddToCart(item)}
                      >
                        {!item.is_available
                          ? 'Item Unavailable'
                          : !isAcceptingOrders
                          ? 'Counter Closed'
                          : inCartQty > 0
                          ? `In Cart (${inCartQty}) + Add More`
                          : '+ Add to Cart'}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}

      {/* Floating Bottom Cart Bar */}
      {totalItems > 0 && (
        <div
          style={{
            position: 'fixed',
            bottom: '1.5rem',
            right: '1.5rem',
            zIndex: 100,
            backgroundColor: 'var(--sqms-brand)',
            color: 'var(--sqms-brand-on)',
            padding: '0.75rem 1.25rem',
            borderRadius: '50px',
            boxShadow: '0 10px 25px -5px color-mix(in srgb, var(--sqms-brand) 35%, transparent)',
            display: 'flex',
            alignItems: 'center',
            gap: '1.25rem',
          }}
        >
          <span style={{ fontWeight: 600, fontSize: '0.95rem' }}>
              {totalItems} {totalItems === 1 ? 'item' : 'items'} &bull; ₹{estimatedTotal.toFixed(2)}
          </span>
          <Link
            to="/customer/cart"
            className="btn btn-sm"
            style={{
              backgroundColor: '#ffffff',
              color: 'var(--sqms-brand)',
              fontWeight: 700,
              borderRadius: '25px',
              padding: '0.35rem 0.85rem',
            }}
          >
            Review Cart
          </Link>
        </div>
      )}
    </div>
  );
}
