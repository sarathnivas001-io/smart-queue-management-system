/**
 * Staff Roster & Assignment Management Page for Canteen Administrators.
 *
 * Implements Stage 9.10.4:
 * - Task 7: Staff Management Route (/admin/canteens/:canteenId/staff) with RBAC gating.
 * - Task 8: Dashboard Summary Metrics (Assignments vs Deduplicated Unique Users, Role Distributions).
 * - Task 9: Staff Assignment Creation via AssignStaffModal.
 * - Task 10: Staff Assignment Editing via EditStaffAssignmentModal.
 * - Task 11: Soft-Deactivation Lifecycle & Confirmation.
 * - Task 15: State Isolation, URL Sync, Monotonic Request IDs, AbortController cleanup.
 * - Task 16: Accessible and responsive design.
 */

import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';
import { staffService } from '../../services/staffService.js';
import { canteenService } from '../../services/canteenService.js';
import { fetchAllPages } from '../../services/paginationUtils.js';
import AssignStaffModal from '../../components/admin/AssignStaffModal.jsx';
import EditStaffAssignmentModal from '../../components/admin/EditStaffAssignmentModal.jsx';
import AppIcon from '../../components/AppIcon.jsx';
import counterDisplayName from '../../utils/counterDisplayName.js';

export default function StaffManagement() {
  const { canteenId: routeCanteenId } = useParams();
  const { token, user: currentUser } = useAuth();
  const {
    selectedCanteenId,
    selectedCanteen,
    canManageCanteen,
    loadCanteenDetails,
    setSelectedCanteenIdDirect,
    refreshDashboardMetrics,
  } = useAdmin();

  // State
  const [assignments, setAssignments] = useState([]);
  const [counters, setCounters] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState(null);

  // Search & Filter State
  const [searchQuery, setSearchQuery] = useState('');
  const [roleFilter, setRoleFilter] = useState('ALL'); // 'ALL' | 'MANAGER' | 'OPERATOR' | 'CASHIER'
  const [statusFilter, setStatusFilter] = useState('ALL'); // 'ALL' | 'ACTIVE' | 'INACTIVE'
  const [scopeFilter, setScopeFilter] = useState('ALL'); // 'ALL' | 'CANTEEN_WIDE' | counterId

  // Modal State
  const [isAssignModalOpen, setIsAssignModalOpen] = useState(false);
  const [editingAssignment, setEditingAssignment] = useState(null);
  const [notification, setNotification] = useState(null);

  // Monotonic Request Tracking & AbortController Refs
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

  // 1. URL Route Synchronization
  useEffect(() => {
    if (routeCanteenId) {
      const parsedId = parseInt(routeCanteenId, 10);
      if (!isNaN(parsedId) && parsedId !== selectedCanteenId) {
        setSelectedCanteenIdDirect(parsedId);
        loadCanteenDetails(parsedId);
      }
    }
  }, [routeCanteenId, selectedCanteenId, loadCanteenDetails, setSelectedCanteenIdDirect]);

  // 2. Fetch Assignments and Canteen Counters Concurrently
  const loadRosterData = useCallback(
    async (showLoadingSpinner = true) => {
      const targetCanteenId = routeCanteenId
        ? parseInt(routeCanteenId, 10)
        : selectedCanteenId;

      if (!token || !targetCanteenId || isNaN(targetCanteenId)) {
        setAssignments([]);
        setCounters([]);
        setIsLoading(false);
        return;
      }

      // Abort any in-flight request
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
        // Concurrently fetch all staff assignments across pages and canteen counters
        const [assignmentsResult, countersResult] = await Promise.all([
          fetchAllPages(
            (page, size, sig) =>
              staffService.listStaffAssignments(targetCanteenId, {
                token,
                page,
                size,
                signal: sig,
              }),
            { pageSize: 100, signal: controller.signal }
          ),
          fetchAllPages(
            (page, size, sig) =>
              canteenService.listCounters(targetCanteenId, {
                token,
                page,
                size,
                signal: sig,
              }),
            { pageSize: 100, signal: controller.signal }
          ),
        ]);

        if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

        setAssignments(assignmentsResult.items || []);
        setCounters(countersResult.items || []);
        setLastRefreshedAt(new Date().toISOString());
      } catch (err) {
        if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;
        if (err.name === 'AbortError') return;

        console.error('[StaffManagement] Failed to load staff roster:', err);
        if (err.status === 403) {
          setError('Canteen-wide Manager access is required to manage staff.');
        } else if (err.status === 404) {
          setError('Canteen not found.');
        } else {
          setError(err.message || 'Failed to load staff roster.');
        }
        setAssignments([]);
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
    loadRosterData(true);
  }, [loadRosterData]);

  // 3. Computed Summary Metrics
  const summaryMetrics = useMemo(() => {
    const totalAssignments = assignments.length;
    const activeAssignments = assignments.filter((a) => a.is_active);
    const inactiveAssignments = totalAssignments - activeAssignments.length;

    const managerCount = activeAssignments.filter((a) => a.staff_role === 'MANAGER').length;
    const operatorCount = activeAssignments.filter((a) => a.staff_role === 'OPERATOR').length;
    const cashierCount = activeAssignments.filter((a) => a.staff_role === 'CASHIER').length;

    // Deduplicate distinct active users
    const uniqueActiveUserIds = new Set(activeAssignments.map((a) => a.user_id));
    const uniqueActiveStaffCount = uniqueActiveUserIds.size;

    return {
      totalAssignments,
      activeAssignments: activeAssignments.length,
      inactiveAssignments,
      managerCount,
      operatorCount,
      cashierCount,
      uniqueActiveStaffCount,
    };
  }, [assignments]);

  // 4. Client-side Search and Filtering
  const filteredAssignments = useMemo(() => {
    return assignments.filter((assignment) => {
      // Role filter
      if (roleFilter !== 'ALL' && assignment.staff_role !== roleFilter) return false;

      // Status filter
      if (statusFilter === 'ACTIVE' && !assignment.is_active) return false;
      if (statusFilter === 'INACTIVE' && assignment.is_active) return false;

      // Scope filter
      if (scopeFilter === 'CANTEEN_WIDE' && assignment.counter_id !== null && assignment.counter_id !== undefined) return false;
      if (scopeFilter !== 'ALL' && scopeFilter !== 'CANTEEN_WIDE' && String(assignment.counter_id) !== String(scopeFilter)) return false;

      // Search query filter (matches full name, email, or user ID)
      if (searchQuery.trim()) {
        const query = searchQuery.trim().toLowerCase();
        const nameMatch = assignment.user_full_name?.toLowerCase().includes(query) ?? false;
        const emailMatch = assignment.user_email?.toLowerCase().includes(query) ?? false;
        const userIdMatch = String(assignment.user_id).includes(query);
        const counterNameMatch = assignment.counter_name?.toLowerCase().includes(query) ?? false;
        if (!nameMatch && !emailMatch && !userIdMatch && !counterNameMatch) return false;
      }

      return true;
    });
  }, [assignments, roleFilter, statusFilter, scopeFilter, searchQuery]);

  // Counter lookup helper
  const counterMap = useMemo(() => {
    const map = new Map();
    for (const ctr of counters) {
      map.set(ctr.id, ctr);
    }
    return map;
  }, [counters]);

  const showNotification = (message, type = 'success') => {
    setNotification({ message, type });
    setTimeout(() => {
      setNotification((prev) => (prev?.message === message ? null : prev));
    }, 4000);
  };

  const handleAssignmentCreated = (newAssignment) => {
    showNotification(`Staff member assigned successfully as ${newAssignment.staff_role}!`);
    loadRosterData(false);
    refreshDashboardMetrics();
  };

  const handleAssignmentUpdated = (updatedAssignment) => {
    showNotification(`Staff assignment ${updatedAssignment.id} updated successfully!`);
    loadRosterData(false);
    refreshDashboardMetrics();
  };

  const targetCanteenId = routeCanteenId
    ? parseInt(routeCanteenId, 10)
    : selectedCanteenId;

  // Access restriction gate
  if (!canManageCanteen && !isLoading) {
    return (
      <div className="portal-content staff-management-page sqms-ops-page sqms-admin-page">
        <div className="error-banner p-6">
          <div className="error-title text-lg font-bold mb-2">Access restricted</div>
          <div className="error-message text-sm mb-4">
            A canteen-wide manager assignment is required. Ask a Super Admin to update your access.
          </div>
          <Link to={`/admin/canteens/${targetCanteenId}/overview`} className="btn btn-primary btn-sm">
            Canteen overview
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="portal-content staff-management-page sqms-ops-page sqms-admin-page">
      {/* 1. Header & Actions */}
      <div className="portal-content-header flex justify-between items-start flex-wrap gap-4 mb-6">
        <div>
          <div className="breadcrumb flex items-center gap-2 text-xs text-muted mb-2">
            <Link to="/admin" className="hover:text-primary">
              Admin
            </Link>
            <span>/</span>
            <Link to={`/admin/canteens/${targetCanteenId}/overview`} className="hover:text-primary">
              {selectedCanteen?.name || `Canteen ${targetCanteenId}`}
            </Link>
          </div>

          <div className="flex items-center gap-2 mb-1">
            <h2 className="portal-content-title text-2xl font-bold">Staff</h2>
          </div>
          <p className="portal-content-subtitle text-sm text-muted">
            Manage staff roles and counter access.
          </p>
        </div>

        <div className="header-actions flex items-center gap-3">
          <button
            onClick={() => loadRosterData(false)}
            disabled={isRefreshing || isLoading}
            className="btn btn-outline btn-sm flex items-center gap-1"
            title="Refresh staff list"
          >
            <AppIcon name="refresh" size={15} className={isRefreshing ? 'animate-spin' : ''} />
            {isRefreshing ? 'Refreshing...' : 'Refresh'}
          </button>

          <button
            onClick={() => setIsAssignModalOpen(true)}
            className="btn btn-primary btn-sm flex items-center gap-1 shadow-sm"
            title="Assign an eligible staff member to this canteen"
          >
            <AppIcon name="plus" size={16} />
            <span>Assign Staff</span>
          </button>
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
          <div className="error-title">Roster Error</div>
          <div className="error-message text-sm mb-3">{error}</div>
          <button onClick={() => loadRosterData(true)} className="btn btn-outline btn-xs">
            Retry
          </button>
        </div>
      )}

      {/* 2. Summary Metric Cards (Task 8) */}
      <div className="portal-cards-grid staff-summary-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
        {/* Card 1: Total & Unique Staff */}
        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Assigned Staff
            </span>
            <span className="metric-icon"><AppIcon name="staff" /></span>
          </div>
          <div className="metric-value text-3xl font-extrabold mb-1">
            {isLoading ? '...' : summaryMetrics.uniqueActiveStaffCount}
          </div>
          <div className="metric-subtext text-xs text-muted">
            Unique staff members ({summaryMetrics.totalAssignments} total assignments)
          </div>
        </div>

        {/* Card 2: Operators */}
        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Kitchen Operators
            </span>
            <span className="metric-icon text-primary"><AppIcon name="counter" /></span>
          </div>
          <div className="metric-value text-3xl font-extrabold text-primary mb-1">
            {isLoading ? '...' : summaryMetrics.operatorCount}
          </div>
          <div className="metric-subtext text-xs text-muted">Kitchen and queue</div>
        </div>

        {/* Card 3: Cashiers */}
        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Cashiers
            </span>
            <span className="metric-icon text-secondary"><AppIcon name="staff" /></span>
          </div>
          <div className="metric-value text-3xl font-extrabold text-secondary mb-1">
            {isLoading ? '...' : summaryMetrics.cashierCount}
          </div>
          <div className="metric-subtext text-xs text-muted">Order lookup (read-only)</div>
        </div>

        {/* Card 4: Managers */}
        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Managers
            </span>
            <span className="metric-icon text-warning"><AppIcon name="overview" /></span>
          </div>
          <div className="metric-value text-3xl font-extrabold text-warning mb-1">
            {isLoading ? '...' : summaryMetrics.managerCount}
          </div>
          <div className="metric-subtext text-xs text-muted">
            Administrative & supervisory roles ({summaryMetrics.inactiveAssignments} inactive)
          </div>
        </div>
      </div>

      {/* 3. Search and Filters Toolbar */}
      <div className="portal-card-box staff-filter-toolbar mb-6" aria-label="Staff filters">
        <div className="staff-search-input-wrap">
          <AppIcon name="search" size={16} className="staff-search-icon" />
          <input
            type="search"
            className="form-input staff-search-input"
            aria-label="Search staff"
            placeholder="Search staff..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          {searchQuery && (
            <button type="button" onClick={() => setSearchQuery('')} className="staff-search-clear" aria-label="Clear staff search">
              <AppIcon name="close" size={14} />
            </button>
          )}
        </div>

        <label className="staff-filter-control">
          <span>Role</span>
          <select
            className="form-select"
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
          >
            <option value="ALL">All roles ({assignments.length})</option>
            <option value="OPERATOR">Operators ({summaryMetrics.operatorCount})</option>
            <option value="CASHIER">Cashiers ({summaryMetrics.cashierCount})</option>
            <option value="MANAGER">Managers ({summaryMetrics.managerCount})</option>
          </select>
        </label>

        <label className="staff-filter-control">
          <span>Scope</span>
          <select
            className="form-select"
            value={scopeFilter}
            onChange={(e) => setScopeFilter(e.target.value)}
          >
            <option value="ALL">All scopes</option>
            <option value="CANTEEN_WIDE">Entire canteen</option>
            {counters.map((ctr) => {
              const counterName = counterDisplayName(ctr);
              return (
                <option key={ctr.id} value={ctr.id}>
                  Counter {ctr.counter_number}{counterName ? ` — ${counterName}` : ''}
                </option>
              );
            })}
          </select>
        </label>

        <div className="staff-status-control">
          <span>Status</span>
          <div className="staff-status-segmented" role="group" aria-label="Filter staff by status">
            <button type="button" onClick={() => setStatusFilter('ALL')} aria-pressed={statusFilter === 'ALL'}>All</button>
            <button type="button" onClick={() => setStatusFilter('ACTIVE')} aria-pressed={statusFilter === 'ACTIVE'}>Active</button>
            <button type="button" onClick={() => setStatusFilter('INACTIVE')} aria-pressed={statusFilter === 'INACTIVE'}>Deactivated</button>
          </div>
        </div>
      </div>

      {/* 4. Staff Roster Table & Cards */}
      {isLoading ? (
        <div className="portal-card-box p-12 text-center">
          <div className="loading-spinner mb-3"></div>
          <p className="text-muted text-sm">Loading staff...</p>
        </div>
      ) : filteredAssignments.length === 0 ? (
        <div className="portal-card-box p-12 text-center">
          <AppIcon name="staff" size={34} className="block mb-3 text-muted" />
          {assignments.length === 0 ? (
            <>
              <h3 className="text-lg font-bold mb-1">No Staff Assigned Yet</h3>
              <p className="text-sm text-muted max-w-md mx-auto mb-4">
                This canteen does not have any staff assignments configured. Assign kitchen operators or cashiers
                to manage queue tokens and order preparation.
              </p>
              <button
                onClick={() => setIsAssignModalOpen(true)}
                className="btn btn-primary btn-sm"
              >
                Assign First Staff Member
              </button>
            </>
          ) : (
            <>
              <h3 className="text-lg font-bold mb-1">No staff found</h3>
              <p className="text-sm text-muted mb-4">
                No assignments match the current search query or filter selection.
              </p>
              <button
                onClick={() => {
                  setSearchQuery('');
                  setRoleFilter('ALL');
                  setStatusFilter('ALL');
                  setScopeFilter('ALL');
                }}
                className="btn btn-outline btn-sm"
              >
                Clear All Filters
              </button>
            </>
          )}
        </div>
      ) : (
        <div className="portal-card-box overflow-hidden border rounded-xl shadow-sm">
          <div className="overflow-x-auto">
            <table className="portal-table w-full text-left text-sm">
              <thead className="bg-surface/70 border-b text-xs text-muted uppercase font-semibold">
                <tr>
                  <th className="py-3 px-4">Staff Member</th>
                  <th className="py-3 px-4">Operational Role</th>
                  <th className="py-3 px-4">Assignment Scope</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4">Assignment ID</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {filteredAssignments.map((assignment) => {
                  const isManager = assignment.staff_role === 'MANAGER';
                  const isSuperAdmin = currentUser?.role === 'SUPER_ADMIN';
                  const canEditThis = !isManager || isSuperAdmin;

                  // Resolve counter label
                  let scopeLabel = 'Canteen-wide (All Counters)';
                  if (assignment.counter_id !== null && assignment.counter_id !== undefined) {
                    const resolvedCounter = counterMap.get(assignment.counter_id);
                    if (resolvedCounter) {
                      scopeLabel = `Counter ${resolvedCounter.counter_number}: ${resolvedCounter.name}`;
                    } else if (assignment.counter_name) {
                      scopeLabel = `Counter ${assignment.counter_number ?? assignment.counter_id}: ${assignment.counter_name}`;
                    } else {
                      scopeLabel = `Counter ${assignment.counter_id}`;
                    }
                  }

                  return (
                    <tr
                      key={assignment.id}
                      className={`hover:bg-surface/40 transition ${
                        !assignment.is_active ? 'opacity-70 bg-surface/20' : ''
                      }`}
                    >
                      {/* Staff Member Identity */}
                      <td className="py-3 px-4">
                        <div className="staff-identity-cell">
                          <span className="staff-avatar" aria-hidden="true">
                            {assignment.user_full_name
                              ?.trim()
                              .split(/\s+/)
                              .slice(0, 2)
                              .map((part) => part.charAt(0).toUpperCase())
                              .join('') || 'U'}
                          </span>
                          <span>
                            <span className="font-bold text-foreground staff-name">
                              {assignment.user_full_name || `User ${assignment.user_id}`}
                            </span>
                            <span className="text-xs text-muted staff-email">
                              {assignment.user_email || 'Email not loaded'}
                            </span>
                          </span>
                        </div>
                      </td>

                      {/* Operational Role Badge */}
                      <td className="py-3 px-4">
                        <span
                          className={`badge text-xs font-semibold ${
                            assignment.staff_role === 'MANAGER'
                              ? 'badge-warning font-bold'
                              : assignment.staff_role === 'OPERATOR'
                              ? 'badge-primary'
                              : 'badge-secondary'
                          }`}
                        >
                          {assignment.staff_role === 'MANAGER' && '  '}
                          {assignment.staff_role}
                        </span>
                      </td>

                      {/* Assignment Scope */}
                      <td className="py-3 px-4 text-xs font-medium">
                        {assignment.counter_id === null || assignment.counter_id === undefined ? (
                          <span className="flex items-center gap-1.5 text-primary">
                            <AppIcon name="building" size={14} />
                            <span>{scopeLabel}</span>
                          </span>
                        ) : (
                          <span className="flex items-center gap-1.5 text-foreground">
                            <AppIcon name="counter" size={14} />
                            <span>{scopeLabel}</span>
                          </span>
                        )}
                      </td>

                      {/* Status Pill */}
                      <td className="py-3 px-4">
                        <span className={`status-pill ${assignment.is_active ? 'connected' : 'error'}`}>
                          {assignment.is_active ? 'Active' : 'Deactivated'}
                        </span>
                      </td>

                      {/* Assignment ID */}
                      <td className="py-3 px-4 text-xs font-mono text-muted">
                        {assignment.id}
                      </td>

                      {/* Action Controls */}
                      <td className="py-3 px-4 text-right">
                        <div className="staff-row-actions">
                          {canEditThis ? (
                            <button
                              onClick={() => setEditingAssignment(assignment)}
                              className="btn btn-outline btn-xs flex items-center gap-1"
                              title="Edit staff assignment"
                            >
                              <AppIcon name="edit" size={14} />
                              <span>Edit</span>
                            </button>
                          ) : (
                            <span className="badge badge-warning staff-action-indicator" title="Only a Super Admin can edit this assignment">Manager</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 5. Modals */}
      <AssignStaffModal
        isOpen={isAssignModalOpen}
        onClose={() => setIsAssignModalOpen(false)}
        canteenId={targetCanteenId}
        counters={counters}
        onSuccess={handleAssignmentCreated}
      />

      <EditStaffAssignmentModal
        isOpen={Boolean(editingAssignment)}
        onClose={() => setEditingAssignment(null)}
        assignment={editingAssignment}
        canteenId={targetCanteenId}
        counters={counters}
        onSuccess={handleAssignmentUpdated}
      />
    </div>
  );
}
