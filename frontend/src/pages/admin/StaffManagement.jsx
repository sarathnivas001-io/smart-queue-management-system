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
          setError('Access denied: You do not possess canteen-wide Manager permissions to view or manage the staff roster.');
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
    showNotification(`Staff assignment #${updatedAssignment.id} updated successfully!`);
    loadRosterData(false);
    refreshDashboardMetrics();
  };

  const targetCanteenId = routeCanteenId
    ? parseInt(routeCanteenId, 10)
    : selectedCanteenId;

  // Access restriction gate
  if (!canManageCanteen && !isLoading) {
    return (
      <div className="portal-content staff-management-page">
        <div className="error-banner p-6">
          <div className="error-title text-lg font-bold mb-2">Access Restricted: Staff Management</div>
          <div className="error-message text-sm mb-4">
            You do not possess an active canteen-wide <strong>MANAGER</strong> assignment for this canteen.
            Under SQMS least-privilege security policies, only Canteen Administrators with canteen-wide management
            authority or global Super Administrators can access the staff roster or assign personnel.
          </div>
          <Link to={`/admin/canteens/${targetCanteenId}/overview`} className="btn btn-primary btn-sm">
            Return to Canteen Overview
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="portal-content staff-management-page">
      {/* 1. Header & Actions */}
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
            <span className="text-foreground font-semibold">Staff Roster</span>
          </div>

          <div className="flex items-center gap-2 mb-1">
            <h2 className="portal-content-title text-2xl font-bold">Staff Management</h2>
            {selectedCanteen && (
              <span className="badge badge-subtle text-xs">
                {selectedCanteen.name} ({selectedCanteen.code})
              </span>
            )}
          </div>
          <p className="portal-content-subtitle text-sm text-muted">
            Provision operational staff, configure counter-specific or canteen-wide roles, and manage active permissions.
          </p>
        </div>

        <div className="header-actions flex items-center gap-3">
          <button
            onClick={() => loadRosterData(false)}
            disabled={isRefreshing || isLoading}
            className="btn btn-outline btn-sm flex items-center gap-1"
            title="Refresh staff assignments and metrics"
          >
            <span className={isRefreshing ? 'animate-spin' : ''}>🔄</span>
            {isRefreshing ? 'Refreshing...' : 'Refresh'}
          </button>

          <button
            onClick={() => setIsAssignModalOpen(true)}
            className="btn btn-primary btn-sm flex items-center gap-1 shadow-sm"
            title="Assign an eligible staff member to this canteen"
          >
            <span>➕👤</span>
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
            Retry Connection
          </button>
        </div>
      )}

      {/* 2. Summary Metric Cards (Task 8) */}
      <div className="portal-cards-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
        {/* Card 1: Total & Unique Staff */}
        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Assigned Personnel
            </span>
            <span className="metric-icon">👥</span>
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
            <span className="metric-icon text-primary">🍳</span>
          </div>
          <div className="metric-value text-3xl font-extrabold text-primary mb-1">
            {isLoading ? '...' : summaryMetrics.operatorCount}
          </div>
          <div className="metric-subtext text-xs text-muted">Order preparation & token advance</div>
        </div>

        {/* Card 3: Cashiers */}
        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Cashiers
            </span>
            <span className="metric-icon text-secondary">💵</span>
          </div>
          <div className="metric-value text-3xl font-extrabold text-secondary mb-1">
            {isLoading ? '...' : summaryMetrics.cashierCount}
          </div>
          <div className="metric-subtext text-xs text-muted">Read-only queue & order inquiries</div>
        </div>

        {/* Card 4: Managers */}
        <div className="portal-card-box metric-card p-4">
          <div className="card-box-header flex justify-between items-center mb-1">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">
              Managers
            </span>
            <span className="metric-icon text-warning">⭐</span>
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
      <div className="portal-card-box p-4 mb-6 flex flex-wrap gap-4 items-center justify-between">
        {/* Search Input */}
        <div className="flex items-center gap-3 flex-1 min-w-[260px]">
          <div className="relative w-full max-w-md">
            <input
              type="text"
              className="form-input w-full pl-9 text-sm"
              placeholder="Search by staff name, email, or user ID..."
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

        {/* Filter Dropdowns / Pills */}
        <div className="flex flex-wrap items-center gap-3">
          {/* Role Filter */}
          <div className="flex items-center gap-1.5 text-xs">
            <span className="font-semibold text-muted">Role:</span>
            <select
              className="form-select text-xs py-1 px-2.5 rounded-lg"
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value)}
            >
              <option value="ALL">All Roles ({assignments.length})</option>
              <option value="OPERATOR">Operators ({summaryMetrics.operatorCount})</option>
              <option value="CASHIER">Cashiers ({summaryMetrics.cashierCount})</option>
              <option value="MANAGER">Managers ({summaryMetrics.managerCount})</option>
            </select>
          </div>

          {/* Scope Filter */}
          <div className="flex items-center gap-1.5 text-xs">
            <span className="font-semibold text-muted">Scope:</span>
            <select
              className="form-select text-xs py-1 px-2.5 rounded-lg"
              value={scopeFilter}
              onChange={(e) => setScopeFilter(e.target.value)}
            >
              <option value="ALL">All Scopes</option>
              <option value="CANTEEN_WIDE">Canteen-wide Only</option>
              {counters.map((ctr) => (
                <option key={ctr.id} value={ctr.id}>
                  Counter #{ctr.counter_number}: {ctr.name}
                </option>
              ))}
            </select>
          </div>

          {/* Status Filter */}
          <div className="flex items-center gap-1.5 text-xs">
            <span className="font-semibold text-muted">Status:</span>
            <div className="flex border rounded-lg p-0.5 bg-background text-xs">
              <button
                onClick={() => setStatusFilter('ALL')}
                className={`px-2.5 py-1 rounded font-medium transition ${
                  statusFilter === 'ALL' ? 'bg-primary text-white shadow-sm' : 'text-muted hover:text-foreground'
                }`}
              >
                All
              </button>
              <button
                onClick={() => setStatusFilter('ACTIVE')}
                className={`px-2.5 py-1 rounded font-medium transition ${
                  statusFilter === 'ACTIVE' ? 'bg-primary text-white shadow-sm' : 'text-muted hover:text-foreground'
                }`}
              >
                Active
              </button>
              <button
                onClick={() => setStatusFilter('INACTIVE')}
                className={`px-2.5 py-1 rounded font-medium transition ${
                  statusFilter === 'INACTIVE' ? 'bg-primary text-white shadow-sm' : 'text-muted hover:text-foreground'
                }`}
              >
                Deactivated
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* 4. Staff Roster Table & Cards */}
      {isLoading ? (
        <div className="portal-card-box p-12 text-center">
          <div className="loading-spinner mb-3"></div>
          <p className="text-muted text-sm">Loading staff assignments and verifying permissions...</p>
        </div>
      ) : filteredAssignments.length === 0 ? (
        <div className="portal-card-box p-12 text-center">
          <span className="text-4xl mb-3 block">👥</span>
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
              <h3 className="text-lg font-bold mb-1">No Matching Staff Assignments</h3>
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
                      scopeLabel = `Counter #${resolvedCounter.counter_number}: ${resolvedCounter.name}`;
                    } else if (assignment.counter_name) {
                      scopeLabel = `Counter #${assignment.counter_number ?? assignment.counter_id}: ${assignment.counter_name}`;
                    } else {
                      scopeLabel = `Counter #${assignment.counter_id}`;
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
                        <div className="font-bold text-foreground">
                          {assignment.user_full_name || `User #${assignment.user_id}`}
                        </div>
                        <div className="text-xs text-muted">
                          {assignment.user_email || 'Email not loaded'}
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
                          {assignment.staff_role === 'MANAGER' && '⭐ '}
                          {assignment.staff_role}
                        </span>
                      </td>

                      {/* Assignment Scope */}
                      <td className="py-3 px-4 text-xs font-medium">
                        {assignment.counter_id === null || assignment.counter_id === undefined ? (
                          <span className="flex items-center gap-1.5 text-primary">
                            <span>🏢</span>
                            <span>{scopeLabel}</span>
                          </span>
                        ) : (
                          <span className="flex items-center gap-1.5 text-foreground">
                            <span>🔢</span>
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
                        #{assignment.id}
                      </td>

                      {/* Action Controls */}
                      <td className="py-3 px-4 text-right">
                        {canEditThis ? (
                          <button
                            onClick={() => setEditingAssignment(assignment)}
                            className="btn btn-outline btn-xs flex items-center gap-1 ml-auto"
                            title="Edit staff role, counter scope, or active status"
                          >
                            <span>✏️</span>
                            <span>Edit</span>
                          </button>
                        ) : (
                          <button
                            disabled
                            className="btn btn-outline btn-xs opacity-50 cursor-not-allowed ml-auto"
                            title="Protected Manager Assignment (Super Admin access required)"
                          >
                            <span>🔒 Manager</span>
                          </button>
                        )}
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
