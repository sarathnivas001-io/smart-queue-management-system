/**
 * Category Management Page for Canteen Administrators.
 *
 * Implements Stage 9.10.5 Task 9:
 * - Header with canteen context, manual refresh, last refreshed timestamp, and Add Category trigger.
 * - Authoritative Summary Metrics: Total Categories, Active Categories, Inactive Categories.
 * - Full multi-page collection traversal via fetchAllPages (no silent 100-record truncation).
 * - Real-time name search, status filtering (ALL, ACTIVE, INACTIVE), and sorting by display_order or name.
 * - Modals for Category Creation and Editing with confirmation deactivation safety.
 * - Least-privilege permission awareness: Only canManageCanteen may perform mutations.
 * - State isolation, monotonic request tracking, and AbortController cancellation.
 */

import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';
import { menuService } from '../../services/menuService.js';
import { fetchAllPages } from '../../services/paginationUtils.js';
import CreateCategoryModal from '../../components/admin/CreateCategoryModal.jsx';
import EditCategoryModal from '../../components/admin/EditCategoryModal.jsx';

export default function CategoryManagement() {
  const { canteenId: routeCanteenId } = useParams();
  const { token, user } = useAuth();
  const {
    selectedCanteenId,
    selectedCanteen,
    canManageCanteen,
    loadCanteenDetails,
    setSelectedCanteenIdDirect,
  } = useAdmin();

  // Categories Collection State
  const [categories, setCategories] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState(null);

  // Search & Filter State
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL'); // 'ALL' | 'ACTIVE' | 'INACTIVE'
  const [sortBy, setSortBy] = useState('DISPLAY_ORDER'); // 'DISPLAY_ORDER' | 'NAME_ASC' | 'NAME_DESC'

  // Modals & Notifications
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [editingCategory, setEditingCategory] = useState(null);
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

  // Load all categories for the selected canteen
  const loadCategories = useCallback(async () => {
    const activeCanteenId = routeCanteenId ? Number(routeCanteenId) : selectedCanteenId;
    if (!token || !activeCanteenId) {
      setCategories([]);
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
      const result = await fetchAllPages(
        (page, size, signal) =>
          menuService.listCategories(activeCanteenId, {
            token,
            page,
            size,
            signal,
          }),
        { pageSize: 100, signal: abortController.signal }
      );

      if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

      const loadedCategories = result.items || [];
      setCategories(loadedCategories);
      setLastRefreshedAt(new Date());
    } catch (err) {
      if (err.name === 'AbortError') return;
      if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

      console.error('[CategoryManagement] Error loading categories:', err);
      setError(err.message || 'Failed to load categories. Please check your network connection.');
      setCategories([]);
    } finally {
      if (isMountedRef.current && currentReqId === requestIdRef.current) {
        setIsLoading(false);
        setIsRefreshing(false);
      }
    }
  }, [token, routeCanteenId, selectedCanteenId]);

  useEffect(() => {
    setIsLoading(true);
    loadCategories();
  }, [loadCategories]);

  // Show temporary banner notification
  const showNotification = useCallback((message, type = 'success') => {
    setNotification({ message, type });
    setTimeout(() => {
      if (isMountedRef.current) {
        setNotification(null);
      }
    }, 4000);
  }, []);

  // Summary Metrics
  const metrics = useMemo(() => {
    const total = categories.length;
    const active = categories.filter((c) => c.is_active).length;
    const inactive = total - active;
    return { total, active, inactive };
  }, [categories]);

  // Filtered & Sorted Categories
  const filteredCategories = useMemo(() => {
    return categories
      .filter((cat) => {
        // Status filter
        if (statusFilter === 'ACTIVE' && !cat.is_active) return false;
        if (statusFilter === 'INACTIVE' && cat.is_active) return false;

        // Search query
        if (searchQuery.trim()) {
          const query = searchQuery.toLowerCase().trim();
          const matchName = cat.name.toLowerCase().includes(query);
          const matchId = String(cat.id).includes(query);
          return matchName || matchId;
        }

        return true;
      })
      .sort((a, b) => {
        if (sortBy === 'NAME_ASC') {
          return a.name.localeCompare(b.name);
        }
        if (sortBy === 'NAME_DESC') {
          return b.name.localeCompare(a.name);
        }
        // Default: display_order ascending, secondary sort by name
        if (a.display_order !== b.display_order) {
          return a.display_order - b.display_order;
        }
        return a.name.localeCompare(b.name);
      });
  }, [categories, statusFilter, searchQuery, sortBy]);

  // Quick Activation Toggle
  const handleQuickToggleActive = async (category) => {
    if (!canManageCanteen) return;

    const activeCanteenId = routeCanteenId ? Number(routeCanteenId) : selectedCanteenId;
    const targetStatus = !category.is_active;

    try {
      const updated = await menuService.updateCategory(
        activeCanteenId,
        category.id,
        { is_active: targetStatus },
        { token }
      );

      setCategories((prev) =>
        prev.map((c) => (c.id === updated.id ? { ...c, ...updated } : c))
      );
      showNotification(
        `Category "${updated.name}" is now ${updated.is_active ? 'active' : 'deactivated'}.`
      );
    } catch (err) {
      console.error('[CategoryManagement] Failed to toggle category status:', err);
      showNotification(err.message || 'Failed to update category status.', 'error');
    }
  };

  const activeCanteenId = routeCanteenId ? Number(routeCanteenId) : selectedCanteenId;

  return (
    <div className="portal-content category-management-page space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-base-200">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-2xl">📁</span>
            <h1 className="text-2xl font-bold tracking-tight">Category Management</h1>
          </div>
          <p className="text-sm text-muted mt-1">
            {selectedCanteen ? (
              <>
                Managing menu categories for <strong>{selectedCanteen.name}</strong> ({selectedCanteen.code})
              </>
            ) : (
              'Organize food items into customer-facing menu sections and display sequences.'
            )}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadCategories}
            className={`btn btn-outline btn-sm ${isRefreshing ? 'loading' : ''}`}
            disabled={isRefreshing || isLoading}
            title="Refresh categories list"
          >
            🔄 Refresh
          </button>

          {canManageCanteen && (
            <button
              type="button"
              onClick={() => setIsCreateModalOpen(true)}
              className="btn btn-primary btn-sm"
              disabled={isLoading}
            >
              ➕ Add Category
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

      {/* Permission Restriction Notice */}
      {!canManageCanteen && !isLoading && (
        <div className="alert alert-info text-sm p-4 rounded-lg border border-info/30 bg-info/10">
          <div className="flex items-start gap-2">
            <span className="text-lg">ℹ️</span>
            <div>
              <span className="font-semibold block">Read-Only Category Overview</span>
              <p className="text-xs text-muted mt-0.5">
                Canteen-wide Manager privileges are required to create, reorder, edit, or deactivate categories.
                Your current operational assignment allows read-only visibility.
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Summary Metrics Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="card bg-base-100 shadow-sm border border-base-200 p-4 rounded-xl">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted">Total Categories</div>
          <div className="text-2xl font-bold mt-1 text-primary">
            {isLoading ? '...' : metrics.total}
          </div>
          <div className="text-xs text-muted mt-1">Configured for this canteen</div>
        </div>

        <div className="card bg-base-100 shadow-sm border border-base-200 p-4 rounded-xl">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted">Active Categories</div>
          <div className="text-2xl font-bold mt-1 text-success">
            {isLoading ? '...' : metrics.active}
          </div>
          <div className="text-xs text-muted mt-1">Visible to customer menu browsing</div>
        </div>

        <div className="card bg-base-100 shadow-sm border border-base-200 p-4 rounded-xl">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted">Inactive Categories</div>
          <div className="text-2xl font-bold mt-1 text-neutral">
            {isLoading ? '...' : metrics.inactive}
          </div>
          <div className="text-xs text-muted mt-1">Hidden from customer discovery</div>
        </div>
      </div>

      {/* Search, Filter & Sort Toolbar */}
      <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3 bg-base-100 p-3 rounded-xl border border-base-200">
        <div className="flex-1 max-w-sm">
          <div className="relative">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search category name or ID..."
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
          {/* Status Filter */}
          <div className="join">
            <button
              type="button"
              onClick={() => setStatusFilter('ALL')}
              className={`join-item btn btn-xs ${statusFilter === 'ALL' ? 'btn-active btn-primary' : 'btn-outline'}`}
            >
              All ({metrics.total})
            </button>
            <button
              type="button"
              onClick={() => setStatusFilter('ACTIVE')}
              className={`join-item btn btn-xs ${statusFilter === 'ACTIVE' ? 'btn-active btn-primary' : 'btn-outline'}`}
            >
              Active ({metrics.active})
            </button>
            <button
              type="button"
              onClick={() => setStatusFilter('INACTIVE')}
              className={`join-item btn btn-xs ${statusFilter === 'INACTIVE' ? 'btn-active btn-primary' : 'btn-outline'}`}
            >
              Inactive ({metrics.inactive})
            </button>
          </div>

          {/* Sort Selector */}
          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="select select-bordered select-xs"
            disabled={isLoading}
          >
            <option value="DISPLAY_ORDER">Sort: Display Order</option>
            <option value="NAME_ASC">Sort: Name (A-Z)</option>
            <option value="NAME_DESC">Sort: Name (Z-A)</option>
          </select>
        </div>
      </div>

      {/* Error Alert */}
      {error && (
        <div className="alert alert-error p-4 rounded-xl text-sm flex items-center justify-between">
          <div>
            <span className="font-bold">Error loading categories:</span> {error}
          </div>
          <button type="button" onClick={loadCategories} className="btn btn-outline btn-xs">
            Retry
          </button>
        </div>
      )}

      {/* Categories Table */}
      <div className="card bg-base-100 shadow-sm border border-base-200 rounded-xl overflow-hidden">
        {isLoading ? (
          <div className="p-8 text-center text-muted">
            <span className="loading loading-spinner loading-md"></span>
            <p className="text-sm mt-2">Loading menu categories...</p>
          </div>
        ) : filteredCategories.length === 0 ? (
          <div className="p-12 text-center text-muted">
            <span className="text-4xl block mb-2">📁</span>
            {categories.length === 0 ? (
              <>
                <h4 className="font-bold text-base text-base-content">No Categories Configured</h4>
                <p className="text-sm mt-1 max-w-sm mx-auto">
                  This canteen does not have any menu categories configured yet.
                </p>
                {canManageCanteen && (
                  <button
                    type="button"
                    onClick={() => setIsCreateModalOpen(true)}
                    className="btn btn-primary btn-sm mt-4"
                  >
                    ➕ Create First Category
                  </button>
                )}
              </>
            ) : (
              <>
                <h4 className="font-bold text-base text-base-content">No Matching Categories</h4>
                <p className="text-sm mt-1">No categories match your search and filter criteria.</p>
                <button
                  type="button"
                  onClick={() => {
                    setSearchQuery('');
                    setStatusFilter('ALL');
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
                  <th className="w-16 text-center">Order</th>
                  <th>Category Name</th>
                  <th>Status</th>
                  <th>Last Updated</th>
                  {canManageCanteen && <th className="text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-base-200 text-sm">
                {filteredCategories.map((cat) => (
                  <tr key={cat.id} className="hover:bg-base-200/30 transition-colors">
                    {/* Display Order */}
                    <td className="text-center font-mono font-bold text-primary">
                      <span className="badge badge-sm badge-ghost font-mono">
                        #{cat.display_order}
                      </span>
                    </td>

                    {/* Category Name & ID */}
                    <td>
                      <div className="font-semibold text-base-content flex items-center gap-2">
                        {cat.name}
                      </div>
                      <span className="text-xs text-muted">ID: {cat.id}</span>
                    </td>

                    {/* Status Pill */}
                    <td>
                      <span
                        className={`status-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium ${
                          cat.is_active ? 'connected' : 'error'
                        }`}
                      >
                        <span className="pulse-dot"></span>
                        {cat.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </td>

                    {/* Timestamps */}
                    <td className="text-xs text-muted">
                      {cat.updated_at
                        ? new Date(cat.updated_at).toLocaleDateString(undefined, {
                            month: 'short',
                            day: 'numeric',
                            hour: '2-digit',
                            minute: '2-digit',
                          })
                        : '—'}
                    </td>

                    {/* Actions */}
                    {canManageCanteen && (
                      <td className="text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => setEditingCategory(cat)}
                            className="btn btn-ghost btn-xs"
                            title="Edit Category Details"
                          >
                            ✏️ Edit
                          </button>
                          <button
                            type="button"
                            onClick={() => handleQuickToggleActive(cat)}
                            className={`btn btn-xs ${
                              cat.is_active ? 'btn-outline text-error hover:bg-error hover:text-white' : 'btn-outline text-success hover:bg-success hover:text-white'
                            }`}
                            title={cat.is_active ? 'Deactivate Category' : 'Activate Category'}
                          >
                            {cat.is_active ? 'Deactivate' : 'Activate'}
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Footer with Timestamp */}
        {lastRefreshedAt && !isLoading && (
          <div className="p-3 bg-base-200/30 border-t border-base-200 text-xs text-muted flex items-center justify-between">
            <span>
              Showing {filteredCategories.length} of {categories.length} categories
            </span>
            <span>
              Last refreshed: {lastRefreshedAt.toLocaleTimeString()}
            </span>
          </div>
        )}
      </div>

      {/* Create Category Modal */}
      <CreateCategoryModal
        isOpen={isCreateModalOpen}
        onClose={() => setIsCreateModalOpen(false)}
        onSuccess={(created, msg) => {
          setCategories((prev) => [...prev, created]);
          showNotification(msg);
        }}
        canteenId={activeCanteenId}
      />

      {/* Edit Category Modal */}
      <EditCategoryModal
        isOpen={Boolean(editingCategory)}
        category={editingCategory}
        onClose={() => setEditingCategory(null)}
        onSuccess={(updated, msg) => {
          setCategories((prev) =>
            prev.map((c) => (c.id === updated.id ? { ...c, ...updated } : c))
          );
          showNotification(msg);
        }}
        canteenId={activeCanteenId}
      />
    </div>
  );
}
