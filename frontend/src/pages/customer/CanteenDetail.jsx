/**
 * Canteen Detail & Counter Discovery Page for SQMS.
 *
 * Implements Stage 9.5:
 * - Route: /customer/canteens/:canteenId
 * - Retrieves canteen profile, its configured counters, active service sessions,
 *   and live queue metrics directly from the backend.
 * - Distinguishes between active counters and active service sessions.
 * - Clearly indicates whether each counter is actively accepting orders.
 * - Displays live serving tokens and waiting customer metrics from /queue.
 * - Handles loading, empty, 404 (not found/inactive), and network error states.
 */

import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { canteenService } from '../../services/canteenService.js';
import { asyncPoolSettled } from '../../services/paginationUtils.js';
import counterDisplayName from '../../utils/counterDisplayName.js';
import { useOrderUpdates } from '../../hooks/useOrderUpdates.js';

export default function CanteenDetail() {
  const { canteenId } = useParams();
  const { token } = useAuth();

  const [canteen, setCanteen] = useState(null);
  const [counters, setCounters] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState(null);
  const [isNotFound, setIsNotFound] = useState(false);
  const discoveryRequestIdRef = useRef(0);
  const reconnectControllerRef = useRef(null);

  const fetchDiscoveryData = useCallback(async (signal, { silent = false } = {}) => {
    const requestId = ++discoveryRequestIdRef.current;
    if (!silent) {
      setIsLoading(true);
      setErrorMessage(null);
      setIsNotFound(false);
    }

    try {
      const data = await canteenService.getCanteenDiscoveryData(canteenId, {
        token,
        signal,
      });

      if (signal?.aborted || requestId !== discoveryRequestIdRef.current) return;
      setCanteen(data.canteen);
      setCounters(data.counters || []);
    } catch (err) {
      if (err.name === 'AbortError' || requestId !== discoveryRequestIdRef.current) return;
      if (!silent) {
        if (err.status === 404) {
          setIsNotFound(true);
          setErrorMessage('This canteen is unavailable.');
        } else {
          setErrorMessage(err.message || 'Failed to load canteen and counter details.');
        }
      }
    } finally {
      if (!silent && requestId === discoveryRequestIdRef.current) setIsLoading(false);
    }
  }, [canteenId, token]);

  useEffect(() => {
    const abortController = new AbortController();
    reconnectControllerRef.current = abortController;
    fetchDiscoveryData(abortController.signal);

    return () => {
      abortController.abort();
      if (reconnectControllerRef.current === abortController) {
        reconnectControllerRef.current = null;
      }
      discoveryRequestIdRef.current++;
    };
  }, [fetchDiscoveryData]);

  useEffect(() => () => {
    reconnectControllerRef.current?.abort();
    discoveryRequestIdRef.current++;
  }, []);

  const reconcileAfterReconnect = useCallback(async () => {
    reconnectControllerRef.current?.abort();
    const controller = new AbortController();
    reconnectControllerRef.current = controller;

    const requestId = ++discoveryRequestIdRef.current;
    const targets = counters;
    const results = await asyncPoolSettled(5, targets, async (counter) => {
      const [session, queue] = await Promise.all([
        canteenService.getActiveSession(canteenId, counter.id, { token, signal: controller.signal }),
        canteenService.getQueueStatus(canteenId, counter.id, { token, signal: controller.signal }),
      ]);
      return { counterId: counter.id, session, queue };
    });

    if (controller.signal.aborted || requestId !== discoveryRequestIdRef.current) return;
    const updatesByCounter = new Map(
      results
        .filter((result) => result.status === 'fulfilled')
        .map((result) => [String(result.value.counterId), result.value]),
    );
    setCounters((previous) => previous.map((counter) => {
      const update = updatesByCounter.get(String(counter.id));
      if (!update) return counter;
      return {
        ...counter,
        activeSession: update.session,
        queueStatus: update.queue,
        isAcceptingOrders: Boolean(counter.is_active && update.session?.status === 'ACTIVE'),
      };
    }));
  }, [canteenId, counters, token]);

  const handleWebSocketEvent = useCallback((event) => {
    if (event?.type !== 'queue.updated' || !event.data) return;
    const { counter_id, session_id } = event.data;
    if (!counter_id) return;

    setCounters((previous) => previous.map((counter) => {
      if (String(counter.id) !== String(counter_id)) return counter;
      if (session_id && counter.activeSession?.id && String(counter.activeSession.id) !== String(session_id)) {
        return counter;
      }

      return {
        ...counter,
        queueStatus: {
          ...counter.queueStatus,
          session_id,
          counter_id,
          current_serving_token: event.data.current_serving_token,
          waiting_count: event.data.waiting_count,
        },
      };
    }));
  }, []);

  useOrderUpdates({
    token,
    onEvent: handleWebSocketEvent,
    onReconnect: reconcileAfterReconnect,
    enabled: Boolean(token),
  });

  const formatHours = (opening, closing) => {
    if (!opening && !closing) return 'Daily Operations';
    const cleanOpen = opening ? opening.slice(0, 5) : 'Open';
    const cleanClose = closing ? closing.slice(0, 5) : 'Close';
    return `${cleanOpen} – ${cleanClose}`;
  };

  return (
    <div className="portal-content sqms-customer-page sqms-canteen-detail-page">
      {/* Top Navigation & Breadcrumb */}
      <div className="discovery-toolbar">
        <Link to="/customer" className="btn btn-subtle btn-sm">
          &larr; Back to All Canteens
        </Link>
        <button
          onClick={() => fetchDiscoveryData()}
          className="btn btn-outline btn-sm"
          disabled={isLoading}
        >
          {isLoading ? 'Refreshing...' : '↻ Refresh Status'}
        </button>
      </div>

      {/* Loading State */}
      {isLoading && (
        <div className="state-container">
          <div className="loading-spinner"></div>
          <p className="state-desc">Loading canteen...</p>
        </div>
      )}

      {/* 404 Not Found State */}
      {!isLoading && isNotFound && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">Canteen Not Found</h4>
          <p className="state-desc">
            The requested canteen does not exist or has been deactivated by administration.
          </p>
          <Link to="/customer" className="btn btn-primary btn-sm">
            Return to Available Canteens
          </Link>
        </div>
      )}

      {/* Generic Error State with Retry */}
      {!isLoading && !isNotFound && errorMessage && (
        <div className="state-container">
          <span className="state-icon"> </span>
          <h4 className="state-title">Unable to Load Canteen</h4>
          <p className="state-desc">{errorMessage}</p>
          <button
            onClick={() => fetchDiscoveryData()}
            className="btn btn-primary btn-sm"
          >
            Retry Loading
          </button>
        </div>
      )}

      {/* Canteen Information Banner */}
      {!isLoading && !errorMessage && canteen && (
        <>
          <div className="canteen-detail-banner">
            <div className="canteen-banner-top">
              <div className="canteen-banner-info">
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                  <h2 className="canteen-banner-title">{canteen.name}</h2>
                  <span className="canteen-code-pill">{canteen.code}</span>
                </div>
                <div className="canteen-banner-chips">
                  <span className="canteen-meta-item">
                      {canteen.location || 'Campus Location'}
                  </span>
                  <span className="canteen-meta-item">
                      {formatHours(canteen.opening_time, canteen.closing_time)}
                  </span>
                  <span className="status-pill healthy">Active Canteen</span>
                </div>
              </div>
            </div>
          </div>

          {/* Counter Discovery Section */}
          <div className="discovery-toolbar">
            <div>
              <h3 className="section-title">Service Counters</h3>
              <p className="portal-content-subtitle">
                Explore operational counters, active sessions, and live serving queue status.
              </p>
            </div>
            <div className="status-pill connected">
              {counters.length} {counters.length === 1 ? 'Counter' : 'Counters'} Configured
            </div>
          </div>

          {/* Empty Counters State */}
          {counters.length === 0 ? (
            <div className="state-container">
              <span className="state-icon"> </span>
              <h4 className="state-title">No counters yet</h4>
            </div>
          ) : (
            <div className="counter-grid">
              {counters.map((counter) => {
                const session = counter.activeSession;
                const queue = counter.queueStatus;
                const isAccepting = counter.isAcceptingOrders;
                const counterName = counterDisplayName(counter);

                return (
                  <div
                    key={counter.id}
                    className={`counter-card ${isAccepting ? 'accepting' : 'not-accepting'}`}
                  >
                    <div>
                      <div className="counter-header-row">
                        <span className="counter-number-badge">
                          Counter {counter.counter_number}
                        </span>

                        <span
                          className={`order-acceptance-badge ${
                            isAccepting ? 'accepting' : 'closed'
                          }`}
                        >
                          {isAccepting ? '● Accepting Orders' : '○ Closed for Ordering'}
                        </span>
                      </div>

                      <h4 className="counter-name">{counterName || counter.name}</h4>

                      {/* Active Session & Queue Information */}
                      {session ? (
                        <div className="session-info-panel">
                          <div className="session-name-row">
                            <span className="session-label">Session</span>
                            <span
                              className={`session-status-pill ${session.status.toLowerCase()}`}
                            >
                              {session.status === 'ACTIVE' ? 'Active' : session.status.toLowerCase()}
                            </span>
                          </div>
                          <div className="session-name-val" style={{ marginBottom: '0.75rem' }}>
                            {session.session_name}
                          </div>

                          {/* Queue Status Metrics */}
                          {queue ? (
                            <div className="queue-metrics-grid">
                              <div className="queue-metric-box">
                                <span className="queue-metric-val">
                                  {queue.current_serving_token > 0
                                    ? `${queue.current_serving_token}`
                                    : '—'}
                                </span>
                                <span className="queue-metric-lbl">Serving</span>
                              </div>
                              <div className="queue-metric-box">
                                <span className="queue-metric-val">
                                  {queue.waiting_count}
                                </span>
                                <span className="queue-metric-lbl">Waiting</span>
                              </div>
                              <div className="queue-metric-box">
                                <span className="queue-metric-val">
                                  {queue.last_token_number > 0
                                    ? `${queue.last_token_number}`
                                    : '—'}
                                </span>
                                <span className="queue-metric-lbl">Last Token</span>
                              </div>
                            </div>
                          ) : (
                            <div className="text-xs text-muted" style={{ textAlign: 'center' }}>
                              Queue details unavailable
                            </div>
                          )}
                        </div>
                      ) : (
                        <div className="no-session-banner">
                          <p>No active session</p>
                        </div>
                      )}
                    </div>

                    <div className="canteen-card-footer" style={{ marginTop: '1rem' }}>
                      <span className="text-xs text-muted">
                        {counter.is_active ? 'Counter active' : 'Counter inactive'}
                      </span>
                      <Link
                        to={`/customer/canteens/${canteenId}/counters/${counter.id}/menu`}
                        className="btn btn-primary btn-sm"
                      >
                        Browse Menu
                      </Link>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
