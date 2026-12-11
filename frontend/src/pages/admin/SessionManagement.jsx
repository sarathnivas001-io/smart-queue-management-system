/**
 * Service Session Management Page for Canteen Administrators.
 *
 * Implements Stage 9.10.6:
 * - Phase 6: Header, Summary Metrics, Active Sessions, Idle & Inactive Counters.
 * - Phase 7: StartSessionModal integration with counter-level authorization.
 * - Phase 8: CloseSessionConfirmModal integration with safe closure invariant.
 * - Phase 9: Historical Session Browsing with counter selection, status filter, and pagination.
 * - Phase 10: Session and Queue Snapshot Correlation (REST snapshot labels).
 * - Phase 12: URL Sync, Monotonic Request IDs, AbortController cancellation, and Stale State Isolation.
 */

import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useParams, useSearchParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';
import { canteenService } from '../../services/canteenService.js';
import { sessionService } from '../../services/sessionService.js';
import { fetchAllPages, asyncPoolSettled } from '../../services/paginationUtils.js';
import StartSessionModal from '../../components/admin/StartSessionModal.jsx';
import CloseSessionConfirmModal from '../../components/admin/CloseSessionConfirmModal.jsx';
import AppIcon from '../../components/AppIcon.jsx';
import counterDisplayName from '../../utils/counterDisplayName.js';

export default function SessionManagement() {
  const { canteenId: routeCanteenId } = useParams();
  const [searchParams] = useSearchParams();
  const queryCounterId = searchParams.get('counterId');

  const { token, user } = useAuth();
  const {
    selectedCanteenId,
    selectedCanteen,
    canManageCounter,
    loadCanteenDetails,
    setSelectedCanteenIdDirect,
    refreshDashboardMetrics,
  } = useAdmin();

  // Primary Data State
  const [counters, setCounters] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [notification, setNotification] = useState(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState(null);

  // Historical Sessions State
  const [historyCounterId, setHistoryCounterId] = useState('');
  const [historyStatusFilter, setHistoryStatusFilter] = useState('ALL');
  const [historyPage, setHistoryPage] = useState(1);
  const [historySize] = useState(10);
  const [historyData, setHistoryData] = useState({ items: [], total: 0, pages: 1 });
  const [isLoadingHistory, setIsLoadingHistory] = useState(false);

  // Modal State
  const [isStartModalOpen, setIsStartModalOpen] = useState(false);
  const [startModalInitialCounterId, setStartModalInitialCounterId] = useState(null);
  const [closingSessionTarget, setClosingSessionTarget] = useState(null); // { counter, session }

  // Monotonic Request Refs & AbortControllers
  const requestIdRef = useRef(0);
  const abortControllerRef = useRef(null);
  const historyAbortRef = useRef(null);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (abortControllerRef.current) abortControllerRef.current.abort();
      if (historyAbortRef.current) historyAbortRef.current.abort();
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

  // 2. Fetch Counters with Active Sessions and Queue Snapshots
  const loadSessionsData = useCallback(
    async (showLoadingSpinner = true) => {
      const targetCanteenId = routeCanteenId
        ? parseInt(routeCanteenId, 10)
        : selectedCanteenId;

      if (!token || !targetCanteenId || isNaN(targetCanteenId)) {
        setCounters([]);
        setIsLoading(false);
        return;
      }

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
        // Fetch all counters in this canteen
        const counterResult = await fetchAllPages(
          (page, size, signal) =>
            canteenService.listCounters(targetCanteenId, { token, page, size, signal }),
          { pageSize: 50, signal: controller.signal }
        );

        if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

        const rawCounters = counterResult.items || [];

        // Concurrently fetch active session & queue status for all counters (pool of 5)
        const enrichedCounters = await asyncPoolSettled(5, rawCounters, async (ctr) => {
          try {
            const [session, queue] = await Promise.all([
              sessionService.getActiveSession(targetCanteenId, ctr.id, {
                token,
                signal: controller.signal,
              }),
              sessionService.getQueueStatus(targetCanteenId, ctr.id, {
                token,
                signal: controller.signal,
              }),
            ]);

            // Queue data correlation safety: verify session matches
            const isQueueCorrelated =
              !session || !queue || queue.session_id === session.id;

            return {
              ...ctr,
              activeSession: session,
              queueStatus: isQueueCorrelated ? queue : null,
              queueMismatched: !isQueueCorrelated,
            };
          } catch (err) {
            return {
              ...ctr,
              activeSession: null,
              queueStatus: null,
              fetchError: err.message,
            };
          }
        });

        if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;

        const resolved = enrichedCounters.map((res, idx) =>
          res.status === 'fulfilled'
            ? res.value
            : {
                ...rawCounters[idx],
                activeSession: null,
                queueStatus: null,
                fetchError: 'Failed to load session/queue state',
              }
        );

        setCounters(resolved);
        setLastRefreshedAt(new Date().toLocaleTimeString());

        // Set default history counter if not set
        if (!historyCounterId && resolved.length > 0) {
          setHistoryCounterId(String(resolved[0].id));
        }
      } catch (err) {
        if (!isMountedRef.current || currentReqId !== requestIdRef.current) return;
        console.error('[SessionManagement] Failed to load counters/sessions:', err);
        setError(err.message || 'Failed to retrieve counter sessions.');
      } finally {
        if (isMountedRef.current && currentReqId === requestIdRef.current) {
          setIsLoading(false);
          setIsRefreshing(false);
        }
      }
    },
    [routeCanteenId, selectedCanteenId, token, historyCounterId]
  );

  useEffect(() => {
    loadSessionsData(true);
  }, [loadSessionsData]);

  // Handle URL query counterId if provided (preselect for modal)
  useEffect(() => {
    if (queryCounterId && counters.length > 0) {
      const match = counters.find((c) => c.id === Number(queryCounterId));
      if (match) {
        setHistoryCounterId(String(queryCounterId));
        if (!match.activeSession && canManageCounter(match.id)) {
          setStartModalInitialCounterId(Number(queryCounterId));
          setIsStartModalOpen(true);
        }
      }
    }
  }, [queryCounterId, counters, canManageCounter]);

  // 3. Fetch Historical Sessions for Selected Counter
  const loadHistoricalSessions = useCallback(async () => {
    const targetCanteenId = routeCanteenId
      ? parseInt(routeCanteenId, 10)
      : selectedCanteenId;

    if (!token || !targetCanteenId || !historyCounterId) {
      setHistoryData({ items: [], total: 0, pages: 1 });
      return;
    }

    if (historyAbortRef.current) {
      historyAbortRef.current.abort();
    }
    const controller = new AbortController();
    historyAbortRef.current = controller;

    setIsLoadingHistory(true);

    try {
      const result = await sessionService.listCounterSessions(
        targetCanteenId,
        Number(historyCounterId),
        {
          token,
          status: historyStatusFilter,
          page: historyPage,
          size: historySize,
          signal: controller.signal,
        }
      );

      if (!isMountedRef.current) return;
      setHistoryData(result || { items: [], total: 0, pages: 1 });
    } catch (err) {
      if (!isMountedRef.current) return;
      console.warn('[SessionManagement] Failed to fetch historical sessions:', err);
    } finally {
      if (isMountedRef.current) {
        setIsLoadingHistory(false);
      }
    }
  }, [routeCanteenId, selectedCanteenId, token, historyCounterId, historyStatusFilter, historyPage, historySize]);

  useEffect(() => {
    loadHistoricalSessions();
  }, [loadHistoricalSessions]);

  // Computed Metrics
  const metrics = useMemo(() => {
    const totalCounters = counters.length;
    const activeCounters = counters.filter((c) => c.is_active);
    const activeSessions = counters.filter(
      (c) => c.activeSession && c.activeSession.status === 'ACTIVE'
    );
    const eligibleIdleCounters = counters.filter(
      (c) =>
        c.is_active &&
        (!c.activeSession || c.activeSession.status !== 'ACTIVE') &&
        canManageCounter(c.id)
    );
    const totalWaiting = activeSessions.reduce((acc, c) => {
      const waiting = c.queueStatus?.waiting_count;
      return typeof waiting === 'number' ? acc + waiting : acc;
    }, 0);

    return {
      totalCounters,
      activeCountersCount: activeCounters.length,
      activeSessionsCount: activeSessions.length,
      eligibleIdleCount: eligibleIdleCounters.length,
      totalWaiting,
    };
  }, [counters, canManageCounter]);

  // Handlers
  const handleOpenStartModal = (counterId = null) => {
    setStartModalInitialCounterId(counterId);
    setIsStartModalOpen(true);
  };

  const handleSessionStarted = (newSession) => {
    setNotification({
      type: 'success',
      message: `Service session "${newSession.session_name}" started successfully! Token sequence initialized at 0.`,
    });
    loadSessionsData(false);
    loadHistoricalSessions();
    refreshDashboardMetrics();
  };

  const handleOpenCloseModal = (counter, session) => {
    setClosingSessionTarget({ counter, session });
  };

  const handleSessionClosed = (closedSession) => {
    setNotification({
      type: 'success',
      message: `Session "${closedSession.session_name}" closed successfully. Historical records preserved.`,
    });
    setClosingSessionTarget(null);
    loadSessionsData(false);
    loadHistoricalSessions();
    refreshDashboardMetrics();
  };

  // Format Helpers
  const formatDuration = (startTime, endTime) => {
    if (!startTime) return '—';
    const start = new Date(startTime);
    const end = endTime ? new Date(endTime) : new Date();
    const diffMs = Math.max(0, end - start);
    const diffMins = Math.floor(diffMs / 60000);
    const hours = Math.floor(diffMins / 60);
    const mins = diffMins % 60;
    if (hours > 0) return `${hours}h ${mins}m`;
    return `${mins}m`;
  };

  const currentCanteenIdNum = routeCanteenId
    ? parseInt(routeCanteenId, 10)
    : selectedCanteenId;

  return (
    <div className="sqms-ops-page sqms-admin-page sqms-session-page">
      {/* Header & Controls */}
      <div className="portal-content-header session-page-header">
        <div>
          <h1 className="portal-content-title">Service Sessions</h1>
          <p className="portal-content-subtitle">
            {selectedCanteen?.name || `Canteen ${currentCanteenIdNum}`}
          </p>
        </div>

        <div className="session-page-actions">
          <button
            type="button"
            onClick={() => loadSessionsData(false)}
            disabled={isRefreshing || isLoading}
            className="px-3.5 py-2 text-sm font-medium text-slate-700 dark:text-slate-200 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors flex items-center gap-1.5 shadow-sm"
            title="Refresh sessions"
          >
            <span className={isRefreshing ? 'animate-spin' : ''}>↻</span>
            <span>Refresh</span>
          </button>

          <button
            type="button"
            onClick={() => handleOpenStartModal()}
            disabled={metrics.eligibleIdleCount === 0}
            className="px-4 py-2 text-sm font-medium text-white bg-primary-600 hover:bg-primary-700 rounded-xl shadow-sm transition-colors flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <span>+</span>
            <span>Start Session</span>
          </button>
        </div>
      </div>

      {/* Notification Banner */}
      {notification && (
        <div
          className={`p-4 rounded-xl text-sm flex items-center justify-between border ${
            notification.type === 'success'
              ? 'bg-emerald-50 text-emerald-800 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900'
              : 'bg-red-50 text-red-800 border-red-200 dark:bg-red-950/40 dark:text-red-300 dark:border-red-900'
          }`}
          role="alert"
        >
          <span>{notification.message}</span>
          <button
            type="button"
            onClick={() => setNotification(null)}
            className="text-xs font-bold uppercase tracking-wider ml-4 opacity-70 hover:opacity-100"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Error Alert */}
      {error && (
        <div
          className="p-4 rounded-xl text-sm bg-red-50 text-red-800 border border-red-200 dark:bg-red-950/40 dark:text-red-300 dark:border-red-900"
          role="alert"
        >
          <p className="font-semibold">Error Loading Sessions</p>
          <p className="mt-1 text-xs">{error}</p>
        </div>
      )}

      {/* Summary Metrics Bar */}
      <div className="session-summary-grid grid grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Active Sessions */}
        <div className="p-4 bg-white dark:bg-slate-800/80 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-sm">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 mb-1">
            <span>Active Sessions</span>
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse" />
          </div>
          <div className="text-2xl font-bold text-slate-900 dark:text-white">
            {isLoading ? '—' : metrics.activeSessionsCount}
          </div>
        </div>

        {/* Idle Eligible Counters */}
        <div className="p-4 bg-white dark:bg-slate-800/80 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-sm">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 mb-1">
            <span>Ready to start</span>
            <AppIcon name="sessions" size={16} />
          </div>
          <div className="text-2xl font-bold text-primary-600 dark:text-primary-400">
            {isLoading ? '—' : metrics.eligibleIdleCount}
          </div>
        </div>

        {/* Total Waiting Orders */}
        <div className="p-4 bg-white dark:bg-slate-800/80 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-sm">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 mb-1">
            <span>Waiting</span>
            <AppIcon name="counter" size={16} />
          </div>
          <div className="text-2xl font-bold text-amber-600 dark:text-amber-400">
            {isLoading ? '—' : metrics.totalWaiting}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {lastRefreshedAt ? `Last updated ${lastRefreshedAt}` : 'Queue data is current'}
          </div>
        </div>

        {/* Historical Session Total */}
        <div className="p-4 bg-white dark:bg-slate-800/80 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-sm">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 mb-1">
            <span>Sessions</span>
            <AppIcon name="staff" size={16} />
          </div>
          <div className="text-2xl font-bold text-slate-900 dark:text-white">
            {isLoadingHistory ? '—' : historyData.total}
          </div>
        </div>
      </div>

      {/* SECTION 1: Active Service Sessions */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <AppIcon name="sessions" size={16} /> Active Sessions
          </h2>
        </div>

        {isLoading ? (
          <div className="p-8 text-center text-slate-400 bg-white dark:bg-slate-800/40 rounded-2xl border border-slate-200 dark:border-slate-800">
            <span className="inline-block w-6 h-6 border-2 border-primary-500 border-t-transparent rounded-full animate-spin mb-2" />
            <p className="text-sm">Loading sessions...</p>
          </div>
        ) : metrics.activeSessionsCount === 0 ? (
          <div className="p-8 text-center bg-white dark:bg-slate-800/40 rounded-2xl border border-slate-200 dark:border-slate-800">
            <p className="text-slate-500 dark:text-slate-400 font-medium">
              No active sessions.
            </p>
          </div>
        ) : (
          <div className="active-session-grid">
            {counters
              .filter((c) => c.activeSession && c.activeSession.status === 'ACTIVE')
              .map((ctr) => {
                const session = ctr.activeSession;
                const queue = ctr.queueStatus;
                const canManage = canManageCounter(ctr.id);
                const counterName = counterDisplayName(ctr);

                return (
                  <article key={session.id} className="active-session-card">
                    <div className="active-session-identity">
                      <div className="active-session-title-row">
                        <h3>{session.session_name}</h3>
                        <div className="active-session-statuses">
                          <span className="session-status-badge">In service</span>
                          {!ctr.is_active && <span className="counter-inactive-badge">Counter inactive</span>}
                        </div>
                      </div>
                      <p className="active-session-counter">{counterName || `Counter ${ctr.counter_number}`}</p>
                      {counterName && <span className="active-session-counter-number">Counter {ctr.counter_number}</span>}
                    </div>

                    <div className="active-session-metrics" aria-label="Queue metrics">
                      <div className="active-session-metric">
                        <span>Serving</span>
                        <strong>{session.current_serving_token ?? 0}</strong>
                      </div>
                      <div className="active-session-metric">
                        <span>Last Token</span>
                        <strong>{session.last_token_number ?? 0}</strong>
                      </div>
                      <div className="active-session-metric">
                        <span>Waiting</span>
                        <strong>{queue?.waiting_count ?? '—'}</strong>
                      </div>
                    </div>

                    <div className="active-session-tools">
                      <div className="session-timing-row">
                        <span>Started {new Date(session.start_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                        <span>Duration {formatDuration(session.start_time, null)}</span>
                      </div>
                      <div className="active-session-actions">
                        <Link to={`/staff/canteens/${currentCanteenIdNum}/counters/${ctr.id}/queue`} className="btn btn-outline btn-sm">
                          Open Staff Queue
                        </Link>
                        {canManage ? (
                          <button type="button" onClick={() => handleOpenCloseModal(ctr, session)} className="btn btn-danger btn-sm">
                            Close Session
                          </button>
                        ) : <span className="session-manager-note">Manager required</span>}
                      </div>
                    </div>
                  </article>
                );
              })}
          </div>
        )}
      </div>

      {/* SECTION 2: Idle & Inactive Counters State */}
      <div className="space-y-3 pt-4 border-t border-slate-200 dark:border-slate-800">
        <h2 className="text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
          <AppIcon name="counter" size={16} /> Counter Availability
        </h2>

        {counters.length === 0 ? (
          <p className="text-sm text-slate-400">No counters yet.</p>
        ) : (
          <div className="counter-availability-grid">
            {counters.map((ctr) => {
              const hasActiveSession =
                ctr.activeSession && ctr.activeSession.status === 'ACTIVE';
              const canManage = canManageCounter(ctr.id);
              const isEligible = ctr.is_active && !hasActiveSession && canManage;
              const counterName = counterDisplayName(ctr);

              return (
                <article
                  key={ctr.id}
                  className={`counter-availability-card ${
                    hasActiveSession
                      ? 'is-in-service'
                      : !ctr.is_active
                      ? 'is-inactive'
                      : 'is-idle'
                  }`}
                >
                  <div className="counter-availability-heading">
                    <div>
                      <h3>{counterName || `Counter ${ctr.counter_number}`}</h3>
                      {counterName && <span>Counter {ctr.counter_number}</span>}
                    </div>
                    <span className={`counter-availability-status ${hasActiveSession ? 'is-active' : !ctr.is_active ? 'is-disabled' : 'is-ready'}`}>
                      {hasActiveSession ? 'In service' : !ctr.is_active ? 'Inactive' : 'Idle'}
                    </span>
                  </div>

                  <div className="counter-availability-details">
                    {hasActiveSession && <span>Session: {ctr.activeSession.session_name}</span>}
                    {!ctr.is_active && <span>Activate this counter to start a session.</span>}
                    {!hasActiveSession && ctr.is_active && !canManage && <span>Manager required to start a session.</span>}
                  </div>

                  <div className="counter-availability-actions">
                    {isEligible ? (
                      <button
                        type="button"
                        onClick={() => handleOpenStartModal(ctr.id)}
                        className="btn btn-outline btn-sm"
                      >
                        Start Session
                      </button>
                    ) : null}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      {/* SECTION 3: Historical Session Browsing */}
      <div className="space-y-4 pt-6 border-t border-slate-200 dark:border-slate-800">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <AppIcon name="overview" size={16} /> Session History
            </h2>
            <p className="text-xs text-slate-400">
              Past sessions, token totals and durations.
            </p>
          </div>

          {/* Historical Filter Toolbar */}
          <div className="flex flex-wrap items-center gap-2">
            {/* Counter Filter */}
            <select
              value={historyCounterId}
              onChange={(e) => {
                setHistoryCounterId(e.target.value);
                setHistoryPage(1);
              }}
              className="px-3 py-1.5 text-xs bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl focus:outline-none focus:ring-1 focus:ring-primary-500 font-medium"
            >
              {counters.map((c) => (
                <option key={c.id} value={c.id}>
                  Counter {c.counter_number}{counterDisplayName(c) ? ` — ${counterDisplayName(c)}` : ''}
                </option>
              ))}
            </select>

            {/* Status Filter */}
            <select
              value={historyStatusFilter}
              onChange={(e) => {
                setHistoryStatusFilter(e.target.value);
                setHistoryPage(1);
              }}
              className="px-3 py-1.5 text-xs bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl focus:outline-none focus:ring-1 focus:ring-primary-500 font-medium"
            >
              <option value="ALL">All Statuses</option>
              <option value="CLOSED">CLOSED Only</option>
              <option value="ACTIVE">ACTIVE Only</option>
            </select>
          </div>
        </div>

        {/* Historical Table */}
        <div className="bg-white dark:bg-slate-800/80 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-sm overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/60 text-slate-500 dark:text-slate-400 uppercase font-semibold">
                  <th className="py-3 px-4">Session Name</th>
                  <th className="py-3 px-3">Session ID</th>
                  <th className="py-3 px-3">Status</th>
                  <th className="py-3 px-3">Start Time</th>
                  <th className="py-3 px-3">End Time</th>
                  <th className="py-3 px-3 text-right">Tokens Issued</th>
                  <th className="py-3 px-3 text-right">Final Served</th>
                  <th className="py-3 px-4 text-right">Duration</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                {isLoadingHistory ? (
                  <tr>
                    <td colSpan={8} className="py-8 text-center text-slate-400">
                      <span className="inline-block w-5 h-5 border-2 border-primary-500 border-t-transparent rounded-full animate-spin mb-1" />
                      <p>Loading session history...</p>
                    </td>
                  </tr>
                ) : historyData.items.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="py-8 text-center text-slate-400">
                      No sessions match these filters.
                    </td>
                  </tr>
                ) : (
                  historyData.items.map((row) => (
                    <tr
                      key={row.id}
                      className="hover:bg-slate-50/60 dark:hover:bg-slate-700/40 transition-colors"
                    >
                      <td className="py-3 px-4 font-semibold text-slate-900 dark:text-white">
                        {row.session_name}
                      </td>
                      <td className="py-3 px-3 font-mono text-slate-500 dark:text-slate-400">
                        {row.id}
                      </td>
                      <td className="py-3 px-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                            row.status === 'ACTIVE'
                              ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300'
                              : 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-300'
                          }`}
                        >
                          {row.status}
                        </span>
                      </td>
                      <td className="py-3 px-3 text-slate-600 dark:text-slate-300 whitespace-nowrap">
                        {row.start_time
                          ? new Date(row.start_time).toLocaleString([], {
                              month: 'short',
                              day: 'numeric',
                              hour: '2-digit',
                              minute: '2-digit',
                            })
                          : '—'}
                      </td>
                      <td className="py-3 px-3 text-slate-600 dark:text-slate-300 whitespace-nowrap">
                        {row.end_time
                          ? new Date(row.end_time).toLocaleString([], {
                              month: 'short',
                              day: 'numeric',
                              hour: '2-digit',
                              minute: '2-digit',
                            })
                          : row.status === 'ACTIVE'
                          ? 'In Progress'
                          : '—'}
                      </td>
                      <td className="py-3 px-3 text-right font-mono font-bold text-slate-800 dark:text-slate-200">
                        {row.last_token_number ?? 0}
                      </td>
                      <td className="py-3 px-3 text-right font-mono text-primary-600 dark:text-primary-400">
                        {row.current_serving_token ?? 0}
                      </td>
                      <td className="py-3 px-4 text-right font-mono text-slate-500 dark:text-slate-400">
                        {formatDuration(row.start_time, row.end_time)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Pagination Controls */}
          {historyData.total > historySize && (
            <div className="flex items-center justify-between p-3 border-t border-slate-100 dark:border-slate-700/60 text-xs text-slate-500 dark:text-slate-400">
              <span>
                Showing {(historyPage - 1) * historySize + 1} to{' '}
                {Math.min(historyPage * historySize, historyData.total)} of {historyData.total}{' '}
                sessions
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={historyPage <= 1}
                  onClick={() => setHistoryPage((p) => p - 1)}
                  className="px-3 py-1 bg-slate-100 dark:bg-slate-700 hover:bg-slate-200 dark:hover:bg-slate-600 rounded-lg disabled:opacity-50 transition-colors"
                >
                  Previous
                </button>
                <span className="font-semibold text-slate-700 dark:text-slate-300">
                  Page {historyPage} of {historyData.pages || 1}
                </span>
                <button
                  type="button"
                  disabled={historyPage >= (historyData.pages || 1)}
                  onClick={() => setHistoryPage((p) => p + 1)}
                  className="px-3 py-1 bg-slate-100 dark:bg-slate-700 hover:bg-slate-200 dark:hover:bg-slate-600 rounded-lg disabled:opacity-50 transition-colors"
                >
                  Next
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Start Session Modal */}
      <StartSessionModal
        isOpen={isStartModalOpen}
        onClose={() => setIsStartModalOpen(false)}
        onSuccess={handleSessionStarted}
        canteenId={currentCanteenIdNum}
        counters={counters}
        initialCounterId={startModalInitialCounterId}
      />

      {/* Close Session Confirmation Modal */}
      {closingSessionTarget && (
        <CloseSessionConfirmModal
          isOpen={Boolean(closingSessionTarget)}
          onClose={() => setClosingSessionTarget(null)}
          onSuccess={handleSessionClosed}
          canteenId={currentCanteenIdNum}
          counter={closingSessionTarget.counter}
          session={closingSessionTarget.session}
        />
      )}
    </div>
  );
}
