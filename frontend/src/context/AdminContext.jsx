/**
 * Centralized Canteen Admin Context & State Provider for SQMS.
 *
 * Implements Stage 9.10.2:
 * - Scoped managed canteen discovery for authenticated CANTEEN_ADMIN.
 * - Dynamic permission resolution via /staff/me (canManageCanteen = true only with MANAGER role).
 * - Multi-canteen switching with user-specific persistence: sqms_admin_canteen_id_${userId}.
 * - Monotonic request sequence tracking (canteenRequestIdRef) and immediate stale-state clearing.
 * - Failure-isolated dashboard summary metrics retrieval with REST snapshot freshness.
 * - Authoritative backend error handling and graceful empty states.
 */

import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useAuth } from './AuthContext.jsx';
import { canteenService } from '../services/canteenService.js';
import { staffService } from '../services/staffService.js';
import { fetchAllPages } from '../services/paginationUtils.js';

const AdminContext = createContext(null);

export function AdminProvider({ children }) {
  const { user, token, isAuthenticated } = useAuth();
  const navigate = useNavigate();

  // 1. Canteen Collections State
  const [canteens, setCanteens] = useState([]);
  const [selectedCanteenId, setSelectedCanteenId] = useState(null);
  const [selectedCanteen, setSelectedCanteen] = useState(null);

  // 2. Permissions & Assignments State
  const [canteenAssignments, setCanteenAssignments] = useState([]);
  const [canManageCanteen, setCanManageCanteen] = useState(false);
  const [canCreateCounter, setCanCreateCounter] = useState(false);

  // 3. Operational Summary Metrics State
  const [dashboardMetrics, setDashboardMetrics] = useState(null);

  // 4. Loading & Error States
  const [isLoadingCanteens, setIsLoadingCanteens] = useState(true);
  const [isLoadingCanteen, setIsLoadingCanteen] = useState(false);
  const [isLoadingMetrics, setIsLoadingMetrics] = useState(false);
  const [error, setError] = useState(null);
  const [unauthorizedCanteenId, setUnauthorizedCanteenId] = useState(null);

  // 5. Refs for Stale Response Discarding & Concurrency Protection
  const canteenRequestIdRef = useRef(0);
  const selectedCanteenIdRef = useRef(selectedCanteenId);
  const isMountedRef = useRef(true);

  useEffect(() => {
    selectedCanteenIdRef.current = selectedCanteenId;
  }, [selectedCanteenId]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // User-specific sessionStorage key
  const storageKey = user?.id ? `sqms_admin_canteen_id_${user.id}` : null;

  // ---------------------------------------------------------------------------
  // Step 1: Load Accessible Managed Canteens (Full Multi-Page Traversal)
  // ---------------------------------------------------------------------------
  const loadCanteens = useCallback(async () => {
    if (!token || !isAuthenticated) {
      setCanteens([]);
      setIsLoadingCanteens(false);
      return;
    }

    setIsLoadingCanteens(true);
    setError(null);

    try {
      const result = await fetchAllPages(
        (page, size, signal) => canteenService.listCanteens({ token, page, size, signal }),
        { pageSize: 100 }
      );
      const loaded = result.items || [];
      if (!isMountedRef.current) return;
      setCanteens(loaded);
      return loaded;
    } catch (err) {
      if (!isMountedRef.current) return;
      console.error('[AdminContext] Failed to load accessible canteens:', err);
      setError(err.message || 'Failed to discover managed canteens.');
      setCanteens([]);
      return [];
    } finally {
      if (isMountedRef.current) {
        setIsLoadingCanteens(false);
      }
    }
  }, [token, isAuthenticated]);

  useEffect(() => {
    loadCanteens();
  }, [loadCanteens]);

  // ---------------------------------------------------------------------------
  // Step 2: Canteen Details & Permission Resolution
  // ---------------------------------------------------------------------------
  const loadCanteenDetails = useCallback(
    async (canteenId) => {
      if (!token || !canteenId) {
        setSelectedCanteen(null);
        setCanteenAssignments([]);
        setCanManageCanteen(false);
        setCanCreateCounter(false);
        setDashboardMetrics(null);
        return;
      }

      const currentReqId = ++canteenRequestIdRef.current;
      setIsLoadingCanteen(true);
      setError(null);
      setUnauthorizedCanteenId(null);

      // Immediate clearing of previous canteen data
      setSelectedCanteen(null);
      setCanteenAssignments([]);
      setCanManageCanteen(false);
      setCanCreateCounter(false);
      setDashboardMetrics(null);

      try {
        // Concurrently fetch canteen details and current user assignments for this canteen
        const [canteenDetails, assignments] = await Promise.all([
          canteenService.getCanteenDetails(canteenId, { token }),
          staffService.getMyStaffAssignments(canteenId, { token }),
        ]);

        // Discard response if selection switched while in-flight
        if (!isMountedRef.current || currentReqId !== canteenRequestIdRef.current) {
          return;
        }

        setSelectedCanteen(canteenDetails);
        setCanteenAssignments(assignments);

        // Resolve Management Permissions strictly following backend least-privilege policy:
        // Canteen-wide mutations (PATCH /canteens/{id}, POST /canteens/{id}/counters) require
        // SUPER_ADMIN or an active canteen-wide assignment (counter_id is null/undefined) with MANAGER role.
        const isSuperAdmin = user?.role === 'SUPER_ADMIN';
        const activeAssignments = (assignments || []).filter((a) => a.is_active);
        const canteenWide = activeAssignments.find(
          (a) => a.counter_id === null || a.counter_id === undefined
        );
        const hasCanteenWideManager = isSuperAdmin || canteenWide?.staff_role === 'MANAGER';

        setCanManageCanteen(hasCanteenWideManager);
        setCanCreateCounter(hasCanteenWideManager);

        // Update user-specific persistence
        if (storageKey) {
          sessionStorage.setItem(storageKey, String(canteenId));
        }
      } catch (err) {
        if (!isMountedRef.current || currentReqId !== canteenRequestIdRef.current) {
          return;
        }

        if (err.status === 403) {
          setUnauthorizedCanteenId(canteenId);
          setError(`Access denied: You do not have an active assignment for Canteen #${canteenId}.`);
        } else if (err.status === 404) {
          setError(`Canteen #${canteenId} not found.`);
        } else {
          setError(err.message || 'Failed to load canteen details.');
        }

        setSelectedCanteen(null);
        setCanteenAssignments([]);
        setCanManageCanteen(false);
        setCanCreateCounter(false);
      } finally {
        if (isMountedRef.current && currentReqId === canteenRequestIdRef.current) {
          setIsLoadingCanteen(false);
        }
      }
    },
    [token, storageKey, user]
  );

  // ---------------------------------------------------------------------------
  // Step 3: Operational Summary Metrics
  // ---------------------------------------------------------------------------
  const refreshDashboardMetrics = useCallback(async () => {
    const targetCanteenId = selectedCanteenIdRef.current;
    if (!token || !targetCanteenId) {
      setDashboardMetrics(null);
      return;
    }

    const currentReqId = canteenRequestIdRef.current;
    setIsLoadingMetrics(true);

    try {
      const summary = await canteenService.getCanteenDashboardSummary(targetCanteenId, { token });

      if (!isMountedRef.current || currentReqId !== canteenRequestIdRef.current) {
        return;
      }

      setDashboardMetrics({
        ...summary,
        managedCanteensCount: canteens.length,
      });
    } catch (err) {
      if (!isMountedRef.current || currentReqId !== canteenRequestIdRef.current) {
        return;
      }
      console.error('[AdminContext] Failed to load dashboard metrics:', err);
    } finally {
      if (isMountedRef.current && currentReqId === canteenRequestIdRef.current) {
        setIsLoadingMetrics(false);
      }
    }
  }, [token, canteens.length]);

  // When selected canteen details load successfully, trigger metrics refresh
  useEffect(() => {
    if (selectedCanteen && selectedCanteenId) {
      refreshDashboardMetrics();
    }
  }, [selectedCanteen, selectedCanteenId, refreshDashboardMetrics]);

  // ---------------------------------------------------------------------------
  // Step 4: Canteen Selection & Navigation Helper
  // ---------------------------------------------------------------------------
  const selectCanteen = useCallback(
    (canteenId, shouldNavigate = true) => {
      const numId = parseInt(canteenId, 10);
      if (isNaN(numId)) return;

      if (numId === selectedCanteenId) return;

      setSelectedCanteenId(numId);
      loadCanteenDetails(numId);

      if (shouldNavigate) {
        navigate(`/admin/canteens/${numId}/overview`);
      }
    },
    [selectedCanteenId, loadCanteenDetails, navigate]
  );

  // ---------------------------------------------------------------------------
  // Step 5: Canteen Profile Mutation
  // ---------------------------------------------------------------------------
  const updateCanteenProfile = useCallback(
    async (payload) => {
      const targetCanteenId = selectedCanteenIdRef.current;
      if (!token || !targetCanteenId) {
        throw new Error('No canteen selected.');
      }

      if (!canManageCanteen) {
        throw new Error('Permission denied: Active MANAGER role required to edit canteen profile.');
      }

      const updated = await canteenService.updateCanteen(targetCanteenId, payload, { token });

      if (isMountedRef.current && targetCanteenId === selectedCanteenIdRef.current) {
        setSelectedCanteen(updated);
        // Refresh canteens list in case name changed
        setCanteens((prev) =>
          prev.map((c) => (c.id === updated.id ? { ...c, ...updated } : c))
        );
      }

      return updated;
    },
    [token, canManageCanteen]
  );

  // ---------------------------------------------------------------------------
  // Step 6: Counter-Level Permission Resolution Helper
  // ---------------------------------------------------------------------------
  const canManageCounter = useCallback(
    (counterId) => {
      if (!user) return false;
      if (user.role === 'SUPER_ADMIN') return true;
      if (!counterId) return false;

      const activeAssignments = (canteenAssignments || []).filter((a) => a.is_active);
      const numId = Number(counterId);

      // 1. Counter-specific assignment takes precedence
      const counterMatch = activeAssignments.find((a) => a.counter_id === numId);
      if (counterMatch) {
        return counterMatch.staff_role === 'MANAGER';
      }

      // 2. Fallback to canteen-wide assignment
      const canteenWide = activeAssignments.find(
        (a) => a.counter_id === null || a.counter_id === undefined
      );
      return canteenWide?.staff_role === 'MANAGER';
    },
    [user, canteenAssignments]
  );

  // Clear state on logout
  useEffect(() => {
    if (!isAuthenticated) {
      setCanteens([]);
      setSelectedCanteenId(null);
      setSelectedCanteen(null);
      setCanteenAssignments([]);
      setCanManageCanteen(false);
      setCanCreateCounter(false);
      setDashboardMetrics(null);
      setError(null);
    }
  }, [isAuthenticated]);

  const value = {
    // Data
    canteens,
    selectedCanteenId,
    selectedCanteen,
    canteenAssignments,
    canManageCanteen,
    canCreateCounter,
    canManageCounter,
    dashboardMetrics,
    unauthorizedCanteenId,

    // Status
    isLoadingCanteens,
    isLoadingCanteen,
    isLoadingMetrics,
    error,

    // Actions
    selectCanteen,
    loadCanteenDetails,
    refreshCanteens: loadCanteens,
    refreshCanteenDetails: () => selectedCanteenId && loadCanteenDetails(selectedCanteenId),
    refreshDashboardMetrics,
    updateCanteenProfile,
    setSelectedCanteenIdDirect: setSelectedCanteenId,
  };

  return <AdminContext.Provider value={value}>{children}</AdminContext.Provider>;
}

export function useAdmin() {
  const context = useContext(AdminContext);
  if (!context) {
    throw new Error('useAdmin must be used within an AdminProvider');
  }
  return context;
}
