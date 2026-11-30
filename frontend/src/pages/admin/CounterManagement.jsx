/**
 * Counter Management Page for Canteen Administrators.
 *
 * Implements Stage 9.10.3:
 * - Task 5: Counter Management Page with Header, Summary Metrics, List, Search/Filter, Responsive States.
 * - Task 6: Counter Creation via CreateCounterModal (gated on canCreateCounter).
 * - Task 7: Counter Editing via EditCounterModal (gated on canManageCounter(counterId)).
 * - Task 8: Counter Activation & Deactivation Safety.
 * - Task 9: REST Session and Queue Snapshot Overview (Serving Token, Waiting Count, Session Link).
 * - Task 10: State Isolation, URL Sync, Monotonic Request IDs, AbortController cleanup.
 * - Task 11: Security & Least-Privilege Role Enforcement.
 */

import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';
import { canteenService } from '../../services/canteenService.js';
import { fetchAllPages, asyncPoolSettled } from '../../services/paginationUtils.js';
import CreateCounterModal from '../../components/admin/CreateCounterModal.jsx';
import EditCounterModal from '../../components/admin/EditCounterModal.jsx';

export default function CounterManagement() {
  const { canteenId: routeCanteenId } = useParams();
  const { token, user } = useAuth();
  const {
    selectedCanteenId,
    selectedCanteen,
    canCreateCounter,
    canManageCounter,
    loadCanteenDetails,
    setSelectedCanteenIdDirect,
  } = useAdmin();

  // State
  const [counters, setCounters] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState(null);

  // Search & Filter State
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL'); // 'ALL' | 'ACTIVE' | 'INACTIVE'

  // Modal State
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [editingCounter, setEditingCounter] = useState(null);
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

  // 1. URL Parameter Synchronization
  useEffect(() => {
    if (routeCanteenId) {
      const parsedId = parseInt(routeCanteenId, 10);
      if (!isNaN(parsedId) && parsedId !== selectedCanteenId) {
        setSelectedCanteenIdDirect(parsedId);
        loadCanteenDetails(parsedId);
      }
    }
  }, [routeCanteenId, selectedCanteenId, loadCanteenDetails, setSelectedCanteenIdDirect]);

  // 2. Fetch Counters with Active Session and Queue Snapshots
  const loadCountersWithStatus = useCallback(
    async (showLoadingSpinner = true) => {
      const targetCanteenId = routeCanteenId
        ? parseInt(routeCanteenId, 10)
        : selectedCanteenId;

      if (!token || !targetCanteenId || isNaN(targetCanteenId)) {
        setCounters([]);
        setIsLoading(false);
        return;
      }

      // Abort any pending fetch
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
      const controller = new AbortController();
      abortControllerRef.current = controller;

      const currentReqId = ++requestIdRef.current;
      if (showLoadingSpinner) {
        setIsLoading(true);
      } else {
        setIsRefreshing(true);
      }
      setError(null);

      try {
        // Step 1: Fetch all counters across pages using pagination helper
        const result = await fetchAllPages(
          (page, size, sig) =>
            canteenService.listCounters(targetCanteenId, {
              token,
              page,
              size,
              signal: sig,
            }),
          { pageSize: 100, signal: controller.signal }
        );

        if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

        const rawCounters = result.items || [];

        // Step 2: Fetch active session and queue snapshot for each counter concurrently
        const countersWithDetails = await asyncPoolSettled(5, rawCounters, async (counter) => {
          let session = null;
          let queue = null;

          try {
            session = await canteenService.getActiveSession(targetCanteenId, counter.id, {
              token,
              signal: controller.signal,
            });
          } catch (e) {
            session = null;
          }

          try {
            queue = await canteenService.getQueueStatus(targetCanteenId, counter.id, {
              token,
              signal: controller.signal,
            });
          } catch (e) {
            queue = null;
          }

          return {
            ...counter,
            activeSession: session,
            queueStatus: queue,
          };
        });

        if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

        // Sort counters by counter_number ascending
        const processedCounters = countersWithDetails.map((res, idx) =>
          res.status === 'fulfilled'
            ? res.value
            : { ...rawCounters[idx], activeSession: null, queueStatus: null }
        );
        processedCounters.sort((a, b) => a.counter_number - b.counter_number);

        setCounters(processedCounters);
      } catch (err) {
        if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;
        if (err.name === 'AbortError') return;

        console.error('[CounterManagement] Failed to load counters:', err);
        if (err.status === 403) {
          setError('Access denied: You do not have permissions for this canteen.');
        } else if (err.status === 404) {
          setError('Canteen not found.');
        } else {
          setError(err.message || 'Failed to load counter records.');
        }
        setCounters([]);
      } finally {
        if (isMountedRef.current && currentReqId === requestIdRef.current) {
          setIsLoading(false);
          setIsRefreshing(false);
        }
      }
    },
    [routeCanteenId, selectedCanteenId, token]
  );

  useEffect(() => {
    loadCountersWithStatus(true);
  }, [loadCountersWithStatus]);

  // 3. Computed Summary Metrics
  const summaryMetrics = useMemo(() => {
    const total = counters.length;
    const active = counters.filter((c) => c.is_active).length;
    const inactive = total - active;
    const withActiveSession = counters.filter(
      (c) => c.activeSession && c.activeSession.status === 'ACTIVE'
    ).length;
    return { total, active, inactive, withActiveSession };
  }, [counters]);

  // 4. Client-side Search and Filtering
  const filteredCounters = useMemo(() => {
    return counters.filter((counter) => {
      // Status filter
      if (statusFilter === 'ACTIVE' && !counter.is_active) return false;
      if (statusFilter === 'INACTIVE' && counter.is_active) return false;

      // Search filter (number or name)
      if (searchQuery.trim()) {
        const query = searchQuery.trim().toLowerCase();
        const matchesName = counter.name.toLowerCase().includes(query);
        const matchesNumber = String(counter.counter_number).includes(query);
        if (!matchesName && !matchesNumber) return false;
      }

      return true;
    });
  }, [counters, statusFilter, searchQuery]);

  // Toast notification helper
  const showNotification = (message, type = 'success') => {
    setNotification({ message, type });
    setTimeout(() => {
      setNotification((prev) => (prev?.message === message ? null : prev));
    }, 4000);
  };

  const handleCounterCreated = (newCounter) => {
    showNotification(`Counter #${newCounter.counter_number} (${newCounter.name}) created successfully!`);
    loadCountersWithStatus(false);
  };

  const handleCounterUpdated = (updatedCounter) => {
    showNotification(`Counter #${updatedCounter.counter_number} updated successfully!`);
    loadCountersWithStatus(false);
  };

  const targetCanteenId = routeCanteenId
    ? parseInt(routeCanteenId, 10)
    : selectedCanteenId;

  return (
    <div className="portal-content counter-management-page">
      {/* 1. Header & Quick Actions */}
      <div className="portal-content-header flex justify-between items-start flex-wrap gap-4 mb-6">
        <div>
          <div className="breadcrumb flex items-center gap-2 text-xs text-muted mb-2">
            <Link to="/admin" className="hover:text-primary">
              Admin
            </Link>
            <span>/</span>
            <Link to={`/admin/canteens/${targetCanteenId}/overview`} className="hover:text-primary">
              {selectedCanteen?.name || `Canteen #${targetCanteenId}`}
            </Link>
            <span>/</span>
            <span className="text-foreground font-semibold">Counters</span>
          </div>
          <div className="flex items-center gap-2 mb-1">
            <h2 className="portal-content-title text-2xl font-bold">Counter Management</h2>
            {selectedCanteen && (
              <span className="badge badge-subtle text-xs">
                {selectedCanteen.name} ({selectedCanteen.code})
              </span>
            )}
          </div>
          <p className="portal-content-subtitle text-sm text-muted">
            Configure sequence numbering, active operational status, and monitor queue tokens for fulfillment counters.
          </p>
        </div>

        <div className="header-actions flex items-center gap-3">
          <button
            onClick={() => loadCountersWithStatus(false)}
            disabled={isRefreshing || isLoading}
            className="btn btn-outline btn-sm flex items-center gap-1"
            title="Refresh counter list and live queue metrics"
          >
            <span className={isRefreshing ? 'animate-spin' : ''}>🔄</span>
            {isRefreshing ? 'Refreshing...' : 'Refresh'}
          </button>

          {canCreateCounter ? (
            <button
              onClick={() => setIsCreateModalOpen(true)}
              className="btn btn-primary btn-sm flex items-center gap-1 shadow-sm"
              title="Add a new counter to this canteen"
            >
              <span>➕</span>
              <span>Add Counter</span>
            </button>
          ) : (
            <span
              className="badge badge-warning text-xs cursor-help p-2"
              title="Only users holding an active canteen-wide MANAGER role or SUPER_ADMIN can create counters."
            >
              🔒 Add Counter (Manager Role Required)
            </span>
          )}
        </div>
      </div>

      {/* Floating Notification */}
      {notification && (
        <div
          className={`alert ${
            notification.type === 'error' ? 'alert-error' : 'alert-success'
          } mb-4 flex justify-between items-center shadow-md animate-fade-in`}
        >
          <span>{notification.message}</span>
          <button onClick={() => setNotification(null)} className="btn btn-subtle btn-xs">
            ✕
          </button>
        </div>
      )}

      {/* Error Banner */}
      {error && (
        <div className="error-banner mb-6">
          <div className="error-title">Error Loading Counters</div>
          <div className="error-message text-sm mb-3">{error}</div>
          <button onClick={() => loadCountersWithStatus(true)} className="btn btn-outline btn-xs">
            Retry Connection
          </button>
        </div>
      )}

      {/* 2. Summary Metric Cards */}
      <div className="portal-cards-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Total Counters
            </span>
            <span className="metric-icon">🔢</span>
          </div>
          <div className="metric-value text-3xl font-extrabold mb-1">
            {isLoading ? '...' : summaryMetrics.total}
          </div>
          <div className="metric-subtext text-xs text-muted">Configured for this canteen</div>
        </div>

        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Active Counters
            </span>
            <span className="metric-icon text-success">●</span>
          </div>
          <div className="metric-value text-3xl font-extrabold text-success mb-1">
            {isLoading ? '...' : summaryMetrics.active}
          </div>
          <div className="metric-subtext text-xs text-muted">Accepting orders & sessions</div>
        </div>

        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Deactivated
            </span>
            <span className="metric-icon text-muted">○</span>
          </div>
          <div className="metric-value text-3xl font-extrabold text-muted mb-1">
            {isLoading ? '...' : summaryMetrics.inactive}
          </div>
          <div className="metric-subtext text-xs text-muted">Hidden from customer discovery</div>
        </div>

        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Active Sessions
            </span>
            <span className="metric-icon text-primary">⏱️</span>
          </div>
          <div className="metric-value text-3xl font-extrabold text-primary mb-1">
            {isLoading ? '...' : summaryMetrics.withActiveSession}
          </div>
          <div className="metric-subtext text-xs text-muted">Fulfilling tokens currently</div>
        </div>
      </div>

      {/* 3. Search and Filters Toolbar */}
      <div className="portal-card-box p-4 mb-6 flex flex-wrap gap-4 items-center justify-between">
        <div className="flex items-center gap-3 flex-1 min-w-[260px]">
          <div className="relative w-full max-w-md">
            <input
              type="text"
              className="form-input w-full pl-9 text-sm"
              placeholder="Search by counter name or number..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <span className="absolute left-3 top-2.5 text-muted text-sm">🔍</span>
            {searchQuery && (
              <button
                onClick={() => setSearchQuery('')}
                className="absolute right-3 top-2.5 text-xs text-muted hover:text-foreground"
              >
                ✕
              </button>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-muted">Status:</span>
          <div className="flex border rounded-lg p-0.5 bg-background text-xs">
            <button
              onClick={() => setStatusFilter('ALL')}
              className={`px-3 py-1 rounded font-medium transition ${
                statusFilter === 'ALL'
                  ? 'bg-primary text-white shadow-sm'
                  : 'text-muted hover:text-foreground'
              }`}
            >
              All ({counters.length})
            </button>
            <button
              onClick={() => setStatusFilter('ACTIVE')}
              className={`px-3 py-1 rounded font-medium transition ${
                statusFilter === 'ACTIVE'
                  ? 'bg-primary text-white shadow-sm'
                  : 'text-muted hover:text-foreground'
              }`}
            >
              Active ({summaryMetrics.active})
            </button>
            <button
              onClick={() => setStatusFilter('INACTIVE')}
              className={`px-3 py-1 rounded font-medium transition ${
                statusFilter === 'INACTIVE'
                  ? 'bg-primary text-white shadow-sm'
                  : 'text-muted hover:text-foreground'
              }`}
            >
              Deactivated ({summaryMetrics.inactive})
            </button>
          </div>
        </div>
      </div>

      {/* 4. Counters List & REST Snapshot Table */}
      {isLoading ? (
        <div className="portal-card-box p-12 text-center">
          <div className="loading-spinner mb-3"></div>
          <p className="text-muted text-sm">Loading counter configuration and live session status...</p>
        </div>
      ) : filteredCounters.length === 0 ? (
        <div className="portal-card-box p-12 text-center">
          <span className="text-4xl mb-3 block">🔢</span>
          {counters.length === 0 ? (
            <>
              <h3 className="text-lg font-bold mb-1">No Counters Configured</h3>
              <p className="text-sm text-muted max-w-md mx-auto mb-4">
                This canteen does not have any counters set up yet. Create your first fulfillment counter to start taking customer orders.
              </p>
              {canCreateCounter && (
                <button
                  onClick={() => setIsCreateModalOpen(true)}
                  className="btn btn-primary btn-sm"
                >
                  Create First Counter
                </button>
              )}
            </>
          ) : (
            <>
              <h3 className="text-lg font-bold mb-1">No Matching Counters</h3>
              <p className="text-sm text-muted mb-4">
                No counters match your search query or filter selection.
              </p>
              <button
                onClick={() => {
                  setSearchQuery('');
                  setStatusFilter('ALL');
                }}
                className="btn btn-outline btn-sm"
              >
                Clear Filters
              </button>
            </>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredCounters.map((counter) => {
            const hasActiveSession =
              counter.activeSession && counter.activeSession.status === 'ACTIVE';
            const userCanManageThisCounter = canManageCounter(counter.id);

            return (
              <div
                key={counter.id}
                className={`portal-card-box p-5 border rounded-xl flex flex-col justify-between transition shadow-sm hover:shadow-md ${
                  !counter.is_active ? 'opacity-85 bg-surface/50 border-dashed' : ''
                }`}
              >
                {/* Card Header */}
                <div>
                  <div className="flex items-start justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2">
                      <span className="px-2.5 py-1 rounded-md bg-primary/10 text-primary font-mono font-bold text-sm">
                        #{counter.counter_number}
                      </span>
                      <h4 className="font-bold text-base leading-snug line-clamp-1" title={counter.name}>
                        {counter.name}
                      </h4>
                    </div>
                    <span
                      className={`status-pill shrink-0 ${
                        counter.is_active ? 'connected' : 'error'
                      }`}
                    >
                      {counter.is_active ? 'Active' : 'Deactivated'}
                    </span>
                  </div>

                  <div className="text-xs text-muted mb-4">
                    Counter ID: #{counter.id} • Created:{' '}
                    {counter.created_at ? new Date(counter.created_at).toLocaleDateString() : 'N/A'}
                  </div>

                  {/* REST Session & Queue Snapshot Section (Task 9) */}
                  <div className="p-3 rounded-lg bg-surface border mb-4 space-y-2">
                    <div className="flex justify-between items-center text-xs">
                      <span className="text-muted font-semibold">Service Session:</span>
                      {hasActiveSession ? (
                        <span className="badge badge-success text-[10px] font-bold">
                          ACTIVE SESSION
                        </span>
                      ) : (
                        <span className="badge badge-subtle text-[10px]">No Session</span>
                      )}
                    </div>

                    {hasActiveSession ? (
                      <div className="grid grid-cols-2 gap-2 pt-1 border-t text-xs">
                        <div>
                          <span className="text-muted block text-[10px] uppercase">Serving</span>
                          <span className="font-bold text-primary text-sm font-mono">
                            {counter.queueStatus?.current_serving_token != null
                              ? `#${counter.queueStatus.current_serving_token}`
                              : 'None'}
                          </span>
                        </div>
                        <div>
                          <span className="text-muted block text-[10px] uppercase">Waiting</span>
                          <span className="font-bold text-foreground text-sm font-mono">
                            {counter.queueStatus?.waiting_count ?? 0} orders
                          </span>
                        </div>
                      </div>
                    ) : (
                      <div className="text-xs text-muted italic">
                        {counter.is_active
                          ? 'Session required to start serving customer tokens.'
                          : 'Counter deactivated; no sessions can be started.'}
                      </div>
                    )}

                    <div className="pt-1">
                      <Link
                        to={`/admin/canteens/${targetCanteenId}/sessions`}
                        className="text-xs text-primary hover:underline flex items-center gap-1"
                      >
                        <span>⏱️</span>
                        <span>
                          {hasActiveSession ? 'View Active Session →' : 'Manage Sessions →'}
                        </span>
                      </Link>
                    </div>
                  </div>
                </div>

                {/* Card Action Footer */}
                <div className="pt-3 border-t flex items-center justify-between mt-auto">
                  <span className="text-xs text-muted">
                    {userCanManageThisCounter ? 'Manager access' : 'View only'}
                  </span>

                  {userCanManageThisCounter ? (
                    <button
                      onClick={() => setEditingCounter(counter)}
                      className="btn btn-outline btn-sm flex items-center gap-1"
                      title="Edit counter name, number, or active status"
                    >
                      <span>✏️</span>
                      <span>Edit</span>
                    </button>
                  ) : (
                    <button
                      disabled
                      className="btn btn-outline btn-sm opacity-50 cursor-not-allowed"
                      title="You do not have Manager permissions to modify this counter"
                    >
                      <span>🔒 Locked</span>
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* 5. Modals */}
      <CreateCounterModal
        isOpen={isCreateModalOpen}
        onClose={() => setIsCreateModalOpen(false)}
        canteenId={targetCanteenId}
        onSuccess={handleCounterCreated}
      />

      <EditCounterModal
        isOpen={Boolean(editingCounter)}
        onClose={() => setEditingCounter(null)}
        counter={editingCounter}
        canteenId={targetCanteenId}
        onSuccess={handleCounterUpdated}
      />
    </div>
  );
}
