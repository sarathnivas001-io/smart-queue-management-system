/**
 * Menu Item Management Page for Canteen Administrators.
 *
 * Implements Stage 9.10.5 Task 14:
 * - Header with canteen context, manual refresh, last refreshed timestamp, and Add Menu Item trigger.
 * - Authoritative Summary Metrics: Total Items, Available Items, Unavailable Items.
 * - Multi-page collection traversal via fetchAllPages (no silent 100-record truncation).
 * - Real-time item name search, category filter, counter filter, availability filter, and sorting.
 * - Least-privilege counter scoping: Add Item and mutations gated on canManageCounter(counterId).
 * - Modals for Menu Item Creation and Editing with decimal price preservation and safe image preview.
 * - State isolation, monotonic request tracking, and AbortController cancellation.
 */

import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';
import { menuService } from '../../services/menuService.js';
import { canteenService } from '../../services/canteenService.js';
import { fetchAllPages } from '../../services/paginationUtils.js';
import CreateMenuItemModal from '../../components/admin/CreateMenuItemModal.jsx';
import EditMenuItemModal from '../../components/admin/EditMenuItemModal.jsx';

export default function MenuManagement() {
  const { canteenId: routeCanteenId } = useParams();
  const { token, user } = useAuth();
  const {
    selectedCanteenId,
    selectedCanteen,
    canManageCounter,
    loadCanteenDetails,
    setSelectedCanteenIdDirect,
  } = useAdmin();

  // Data Collections State
  const [menuItems, setMenuItems] = useState([]);
  const [categories, setCategories] = useState([]);
  const [counters, setCounters] = useState([]);

  // Loading & Error State
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState(null);

  // Search & Filter State
  const [searchQuery, setSearchQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('ALL');
  const [counterFilter, setCounterFilter] = useState('ALL');
  const [availabilityFilter, setAvailabilityFilter] = useState('ALL'); // 'ALL' | 'AVAILABLE' | 'UNAVAILABLE'
  const [sortBy, setSortBy] = useState('NAME_ASC'); // 'NAME_ASC' | 'NAME_DESC' | 'PRICE_ASC' | 'PRICE_DESC' | 'PREP_TIME'

  // Modals & Notifications
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [editingItem, setEditingItem] = useState(null);
  const [notification, setNotification] = useState(null);

  // Monotonic Request ID and AbortController Refs
  const requestIdRef = useRef(0);
  const abortControllerRef = useRef(null);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, []);

  // Sync route canteenId with context
  useEffect(() => {
    if (routeCanteenId && Number(routeCanteenId) !== selectedCanteenId) {
      setSelectedCanteenIdDirect(Number(routeCanteenId));
      loadCanteenDetails(Number(routeCanteenId));
    }
  }, [routeCanteenId, selectedCanteenId, setSelectedCanteenIdDirect, loadCanteenDetails]);

  // Load all menu items, categories, and counters for the canteen
  const loadMenuData = useCallback(async () => {
    const activeCanteenId = routeCanteenId ? Number(routeCanteenId) : selectedCanteenId;
    if (!token || !activeCanteenId) {
      setMenuItems([]);
      setCategories([]);
      setCounters([]);
      setIsLoading(false);
      return;
    }

    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const abortController = new AbortController();
    abortControllerRef.current = abortController;
    const currentReqId = ++requestIdRef.current;

    setError(null);
    setIsRefreshing(true);

    try {
      const [itemsRes, categoriesRes, countersRes] = await Promise.all([
        // 1. Fetch all menu items
        fetchAllPages(
          (page, size, signal) =>
            menuService.listMenuItems(activeCanteenId, {
              token,
              page,
              size,
              signal,
            }),
          { pageSize: 100, signal: abortController.signal }
        ),
        // 2. Fetch all categories
        fetchAllPages(
          (page, size, signal) =>
            menuService.listCategories(activeCanteenId, {
              token,
              page,
              size,
              signal,
            }),
          { pageSize: 100, signal: abortController.signal }
        ),
        // 3. Fetch all counters
        fetchAllPages(
          (page, size, signal) =>
            canteenService.getCanteenCounters(activeCanteenId, {
              token,
              page,
              size,
              signal,
            }),
          { pageSize: 100, signal: abortController.signal }
        ),
      ]);

      if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

      setMenuItems(itemsRes.items || []);
      setCategories(categoriesRes.items || []);
      setCounters(countersRes.items || []);
      setLastRefreshedAt(new Date());
    } catch (err) {
      if (err.name === 'AbortError') return;
      if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

      console.error('[MenuManagement] Error loading menu data:', err);
      setError(err.message || 'Failed to load menu items. Please check your network connection.');
      setMenuItems([]);
    } finally {
      if (isMountedRef.current && currentReqId === requestIdRef.current) {
        setIsLoading(false);
        setIsRefreshing(false);
      }
    }
  }, [token, routeCanteenId, selectedCanteenId]);

  useEffect(() => {
    setIsLoading(true);
    loadMenuData();
  }, [loadMenuData]);

  // Show temporary banner notification
  const showNotification = useCallback((message, type = 'success') => {
    setNotification({ message, type });
    setTimeout(() => {
      if (isMountedRef.current) {
        setNotification(null);
      }
    }, 4000);
  }, []);

  // Category and Counter lookup maps
  const categoryMap = useMemo(() => {
    const map = new Map();
    categories.forEach((cat) => map.set(cat.id, cat));
    return map;
  }, [categories]);

  const counterMap = useMemo(() => {
    const map = new Map();
    counters.forEach((ctr) => map.set(ctr.id, ctr));
    return map;
  }, [counters]);

  // Check how many counters this administrator can manage
  const manageableCounters = useMemo(() => {
    return counters.filter((c) => canManageCounter(c.id));
  }, [counters, canManageCounter]);

  // Summary Metrics
  const metrics = useMemo(() => {
    const total = menuItems.length;
    const available = menuItems.filter((i) => i.is_available).length;
    const unavailable = total - available;
    return { total, available, unavailable };
  }, [menuItems]);

  // Filtered & Sorted Menu Items
  const filteredItems = useMemo(() => {
    return menuItems
      .filter((item) => {
        // Availability Filter
        if (availabilityFilter === 'AVAILABLE' && !item.is_available) return false;
        if (availabilityFilter === 'UNAVAILABLE' && item.is_available) return false;

        // Category Filter
        if (categoryFilter !== 'ALL' && item.category_id !== Number(categoryFilter)) return false;

        // Counter Filter
        if (counterFilter !== 'ALL' && item.counter_id !== Number(counterFilter)) return false;

        // Search Query
        if (searchQuery.trim()) {
          const query = searchQuery.toLowerCase().trim();
          const matchName = item.name.toLowerCase().includes(query);
          const matchDesc = item.description?.toLowerCase().includes(query);
          const matchId = String(item.id).includes(query);
          return matchName || matchDesc || matchId;
        }

        return true;
      })
      .sort((a, b) => {
        if (sortBy === 'NAME_ASC') return a.name.localeCompare(b.name);
        if (sortBy === 'NAME_DESC') return b.name.localeCompare(a.name);
        if (sortBy === 'PRICE_ASC') return Number(a.price) - Number(b.price);
        if (sortBy === 'PRICE_DESC') return Number(b.price) - Number(a.price);
        if (sortBy === 'PREP_TIME') {
          return (a.preparation_time_minutes || 0) - (b.preparation_time_minutes || 0);
        }
        return a.id - b.id;
      });
  }, [menuItems, availabilityFilter, categoryFilter, counterFilter, searchQuery, sortBy]);

  // Quick Availability Toggle
  const handleQuickToggleAvailability = async (item) => {
    if (!canManageCounter(item.counter_id)) return;

    const activeCanteenId = routeCanteenId ? Number(routeCanteenId) : selectedCanteenId;
    const targetStatus = !item.is_available;

    try {
      const updated = await menuService.updateMenuItem(
        activeCanteenId,
        item.id,
        { is_available: targetStatus },
        { token }
      );

      setMenuItems((prev) =>
        prev.map((i) => (i.id === updated.id ? { ...i, ...updated } : i))
      );
      showNotification(
        `"${updated.name}" is now marked ${updated.is_available ? 'Available' : 'Unavailable'}.`
      );
    } catch (err) {
      console.error('[MenuManagement] Failed to toggle item availability:', err);
      showNotification(err.message || 'Failed to update item availability.', 'error');
    }
  };

  const activeCanteenId = routeCanteenId ? Number(routeCanteenId) : selectedCanteenId;

  return (
    <div className="portal-content menu-management-page space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-base-200">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-2xl">🍔</span>
            <h1 className="text-2xl font-bold tracking-tight">Menu Item Management</h1>
          </div>
          <p className="text-sm text-muted mt-1">
            {selectedCanteen ? (
              <>
                Managing food catalog, decimal prices, and availability for <strong>{selectedCanteen.name}</strong> ({selectedCanteen.code})
              </>
            ) : (
              'Manage canteen food items, prices, preparation times, and real-time ordering availability.'
            )}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadMenuData}
            className={`btn btn-outline btn-sm ${isRefreshing ? 'loading' : ''}`}
            disabled={isRefreshing || isLoading}
            title="Refresh menu items"
          >
            🔄 Refresh
          </button>

          {manageableCounters.length > 0 && (
            <button
              type="button"
              onClick={() => setIsCreateModalOpen(true)}
              className="btn btn-primary btn-sm"
              disabled={isLoading}
            >
              ➕ Add Menu Item
            </button>
          )}
        </div>
      </div>

      {/* Temporary Notification Banner */}
      {notification && (
        <div
          className={`alert ${
            notification.type === 'error' ? 'alert-error' : 'alert-success'
          } p-3 rounded-lg text-sm flex items-center justify-between shadow-sm animate-fade-in`}
        >
          <span>{notification.message}</span>
          <button
            type="button"
            onClick={() => setNotification(null)}
            className="btn btn-ghost btn-xs btn-circle ml-2"
          >
            ✕
          </button>
        </div>
      )}

      {/* Counter Authority Notice if partial permissions */}
      {!isLoading && manageableCounters.length === 0 && counters.length > 0 && (
        <div className="alert alert-warning text-sm p-4 rounded-lg border border-warning/30 bg-warning/10">
          <div className="flex items-start gap-2">
            <span className="text-lg">🔒</span>
            <div>
              <span className="font-semibold block">Restricted Counter Management</span>
              <p className="text-xs text-muted mt-0.5">
                You do not have Manager privileges over any counters in this canteen. You can browse existing items in read-only mode, but cannot create or modify items.
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Summary Metrics Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="card bg-base-100 shadow-sm border border-base-200 p-4 rounded-xl">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted">Total Food Items</div>
          <div className="text-2xl font-bold mt-1 text-primary">
            {isLoading ? '...' : metrics.total}
          </div>
          <div className="text-xs text-muted mt-1">Configured catalog entries</div>
        </div>

        <div className="card bg-base-100 shadow-sm border border-base-200 p-4 rounded-xl">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted">Available Items</div>
          <div className="text-2xl font-bold mt-1 text-success">
            {isLoading ? '...' : metrics.available}
          </div>
          <div className="text-xs text-muted mt-1">Orderable when category & counter active</div>
        </div>

        <div className="card bg-base-100 shadow-sm border border-base-200 p-4 rounded-xl">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted">Unavailable Items</div>
          <div className="text-2xl font-bold mt-1 text-error">
            {isLoading ? '...' : metrics.unavailable}
          </div>
          <div className="text-xs text-muted mt-1">Temporarily out of stock / hidden</div>
        </div>
      </div>

      {/* Search, Filter & Sort Toolbar */}
      <div className="flex flex-col lg:flex-row items-stretch lg:items-center justify-between gap-3 bg-base-100 p-3 rounded-xl border border-base-200">
        <div className="flex-1 max-w-sm">
          <div className="relative">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search item name, description..."
              className="input input-sm input-bordered w-full pl-8"
              disabled={isLoading}
            />
            <span className="absolute left-2.5 top-2 text-xs text-muted">🔍</span>
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                className="absolute right-2.5 top-1.5 text-xs text-muted hover:text-base-content"
              >
                ✕
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Category Filter */}
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="select select-bordered select-xs"
            disabled={isLoading}
          >
            <option value="ALL">All Categories</option>
            {categories.map((cat) => (
              <option key={cat.id} value={cat.id}>
                {cat.name}
              </option>
            ))}
          </select>

          {/* Counter Filter */}
          <select
            value={counterFilter}
            onChange={(e) => setCounterFilter(e.target.value)}
            className="select select-bordered select-xs"
            disabled={isLoading}
          >
            <option value="ALL">All Counters</option>
            {counters.map((ctr) => (
              <option key={ctr.id} value={ctr.id}>
                Counter #{ctr.counter_number} ({ctr.name})
              </option>
            ))}
          </select>

          {/* Availability Filter Buttons */}
          <div className="join">
            <button
              type="button"
              onClick={() => setAvailabilityFilter('ALL')}
              className={`join-item btn btn-xs ${availabilityFilter === 'ALL' ? 'btn-active btn-primary' : 'btn-outline'}`}
            >
              All ({metrics.total})
            </button>
            <button
              type="button"
              onClick={() => setAvailabilityFilter('AVAILABLE')}
              className={`join-item btn btn-xs ${availabilityFilter === 'AVAILABLE' ? 'btn-active btn-primary' : 'btn-outline'}`}
            >
              Available ({metrics.available})
            </button>
            <button
              type="button"
              onClick={() => setAvailabilityFilter('UNAVAILABLE')}
              className={`join-item btn btn-xs ${availabilityFilter === 'UNAVAILABLE' ? 'btn-active btn-primary' : 'btn-outline'}`}
            >
              Unavailable ({metrics.unavailable})
            </button>
          </div>

          {/* Sort Selector */}
          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="select select-bordered select-xs"
            disabled={isLoading}
          >
            <option value="NAME_ASC">Name (A-Z)</option>
            <option value="NAME_DESC">Name (Z-A)</option>
            <option value="PRICE_ASC">Price (Low to High)</option>
            <option value="PRICE_DESC">Price (High to Low)</option>
            <option value="PREP_TIME">Prep Time</option>
          </select>
        </div>
      </div>

      {/* Error Alert */}
      {error && (
        <div className="alert alert-error p-4 rounded-xl text-sm flex items-center justify-between">
          <div>
            <span className="font-bold">Error loading menu:</span> {error}
          </div>
          <button type="button" onClick={loadMenuData} className="btn btn-outline btn-xs">
            Retry
          </button>
        </div>
      )}

      {/* Menu Items Grid / Table */}
      <div className="card bg-base-100 shadow-sm border border-base-200 rounded-xl overflow-hidden">
        {isLoading ? (
          <div className="p-8 text-center text-muted">
            <span className="loading loading-spinner loading-md"></span>
            <p className="text-sm mt-2">Loading food catalog...</p>
          </div>
        ) : filteredItems.length === 0 ? (
          <div className="p-12 text-center text-muted">
            <span className="text-4xl block mb-2">🍔</span>
            {menuItems.length === 0 ? (
              <>
                <h4 className="font-bold text-base text-base-content">No Menu Items Configured</h4>
                <p className="text-sm mt-1 max-w-sm mx-auto">
                  This canteen does not have any food items in its catalog yet.
                </p>
                {manageableCounters.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setIsCreateModalOpen(true)}
                    className="btn btn-primary btn-sm mt-4"
                  >
                    ➕ Create First Menu Item
                  </button>
                )}
              </>
            ) : (
              <>
                <h4 className="font-bold text-base text-base-content">No Matching Items Found</h4>
                <p className="text-sm mt-1">No items match your active search and filter settings.</p>
                <button
                  type="button"
                  onClick={() => {
                    setSearchQuery('');
                    setCategoryFilter('ALL');
                    setCounterFilter('ALL');
                    setAvailabilityFilter('ALL');
                  }}
                  className="btn btn-subtle btn-xs mt-3"
                >
                  Clear Filters
                </button>
              </>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table w-full">
              <thead>
                <tr className="bg-base-200/50 text-xs text-muted uppercase">
                  <th className="w-16">Item</th>
                  <th>Name & Description</th>
                  <th>Category</th>
                  <th>Counter Scope</th>
                  <th>Price</th>
                  <th>Prep Time</th>
                  <th>Status</th>
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-base-200 text-sm">
                {filteredItems.map((item) => {
                  const cat = categoryMap.get(item.category_id);
                  const ctr = counterMap.get(item.counter_id);
                  const canEditThisItem = canManageCounter(item.counter_id);

                  return (
                    <tr key={item.id} className="hover:bg-base-200/30 transition-colors">
                      {/* Image Thumbnail with Fallback */}
                      <td>
                        <div className="w-12 h-12 rounded-lg bg-base-300 overflow-hidden flex items-center justify-center border border-base-200 shrink-0">
                          {item.image_url ? (
                            <img
                              src={item.image_url}
                              alt={item.name}
                              className="w-full h-full object-cover"
                              onError={(e) => {
                                e.currentTarget.style.display = 'none';
                                e.currentTarget.nextSibling.style.display = 'block';
                              }}
                            />
                          ) : null}
                          <span
                            className="text-lg"
                            style={{ display: item.image_url ? 'none' : 'block' }}
                          >
                            🍔
                          </span>
                        </div>
                      </td>

                      {/* Name & Description */}
                      <td>
                        <div className="font-semibold text-base-content flex items-center gap-2">
                          {item.name}
                        </div>
                        {item.description && (
                          <p className="text-xs text-muted line-clamp-1 max-w-xs mt-0.5">
                            {item.description}
                          </p>
                        )}
                        <span className="text-xs text-muted">ID: {item.id}</span>
                      </td>

                      {/* Category Badge */}
                      <td>
                        {cat ? (
                          <span
                            className={`badge badge-sm ${
                              cat.is_active ? 'badge-ghost' : 'badge-warning text-xs'
                            }`}
                          >
                            {cat.name} {!cat.is_active ? '(Inactive)' : ''}
                          </span>
                        ) : (
                          <span className="text-xs text-muted">Category #{item.category_id}</span>
                        )}
                      </td>

                      {/* Counter Badge */}
                      <td>
                        {ctr ? (
                          <span className="badge badge-sm badge-outline text-xs">
                            Counter #{ctr.counter_number} ({ctr.name})
                          </span>
                        ) : (
                          <span className="text-xs text-muted">Counter #{item.counter_id}</span>
                        )}
                      </td>

                      {/* Decimal Price (₹) */}
                      <td className="font-mono font-bold text-base-content">
                        ₹{Number(item.price).toFixed(2)}
                      </td>

                      {/* Preparation Time */}
                      <td className="text-xs text-muted">
                        {item.preparation_time_minutes !== null && item.preparation_time_minutes !== undefined ? (
                          <span>⏱️ {item.preparation_time_minutes} min</span>
                        ) : (
                          '—'
                        )}
                      </td>

                      {/* Availability Status Pill */}
                      <td>
                        <span
                          className={`status-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium ${
                            item.is_available ? 'connected' : 'error'
                          }`}
                        >
                          <span className="pulse-dot"></span>
                          {item.is_available ? 'Available' : 'Unavailable'}
                        </span>
                      </td>

                      {/* Actions */}
                      <td className="text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          {canEditThisItem ? (
                            <>
                              <button
                                type="button"
                                onClick={() => setEditingItem(item)}
                                className="btn btn-ghost btn-xs"
                                title="Edit Item Details & Price"
                              >
                                ✏️ Edit
                              </button>
                              <button
                                type="button"
                                onClick={() => handleQuickToggleAvailability(item)}
                                className={`btn btn-xs ${
                                  item.is_available
                                    ? 'btn-outline text-error hover:bg-error hover:text-white'
                                    : 'btn-outline text-success hover:bg-success hover:text-white'
                                }`}
                                title={
                                  item.is_available ? 'Mark as Out of Stock' : 'Mark as Available'
                                }
                              >
                                {item.is_available ? 'Unavailable' : 'Available'}
                              </button>
                            </>
                          ) : (
                            <span className="text-xs text-muted" title="You do not manage this item's counter">
                              🔒 Locked
                            </span>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Footer with Item Count and Refresh Timestamp */}
        {lastRefreshedAt && !isLoading && (
          <div className="p-3 bg-base-200/30 border-t border-base-200 text-xs text-muted flex items-center justify-between">
            <span>
              Showing {filteredItems.length} of {menuItems.length} items
            </span>
            <span>
              Last refreshed: {lastRefreshedAt.toLocaleTimeString()}
            </span>
          </div>
        )}
      </div>

      {/* Create Menu Item Modal */}
      <CreateMenuItemModal
        isOpen={isCreateModalOpen}
        onClose={() => setIsCreateModalOpen(false)}
        onSuccess={(created, msg) => {
          setMenuItems((prev) => [...prev, created]);
          showNotification(msg);
        }}
        canteenId={activeCanteenId}
        categories={categories}
        counters={counters}
      />

      {/* Edit Menu Item Modal */}
      <EditMenuItemModal
        isOpen={Boolean(editingItem)}
        item={editingItem}
        onClose={() => setEditingItem(null)}
        onSuccess={(updated, msg) => {
          setMenuItems((prev) =>
            prev.map((i) => (i.id === updated.id ? { ...i, ...updated } : i))
          );
          showNotification(msg);
        }}
        canteenId={activeCanteenId}
        categories={categories}
        counters={counters}
      />
    </div>
  );
}
