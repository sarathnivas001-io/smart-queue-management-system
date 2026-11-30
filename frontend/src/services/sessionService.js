/**
 * Counter Service Session Management API Service for SQMS.
 *
 * Implements REST contracts for:
 * - POST /api/v1/canteens/:canteenId/counters/:counterId/sessions (Create session)
 * - GET /api/v1/canteens/:canteenId/counters/:counterId/sessions (List sessions with pagination & status filter)
 * - GET /api/v1/canteens/:canteenId/counters/:counterId/sessions/active (Active session retrieval)
 * - GET /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId (Session details)
 * - PATCH /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId/close (Close session)
 * - GET /api/v1/canteens/:canteenId/counters/:counterId/queue (Queue metrics snapshot)
 * - GET /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId/orders (Session orders)
 */

import { api } from './api.js';

/**
 * Lists paginated sessions for a specific counter.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {string} [params.status] - Optional SessionStatus filter ('ACTIVE', 'CLOSED', etc.)
 * @param {number} [params.page=1]
 * @param {number} [params.size=20]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<{ items: Array, total: number, page: number, size: number, pages: number }>}
 */
export async function listCounterSessions(canteenId, counterId, { token, status, page = 1, size = 20, signal } = {}) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });

  if (status && status !== 'ALL') {
    queryParams.set('status', status);
  }

  return await api.get(`canteens/${canteenId}/counters/${counterId}/sessions?${queryParams.toString()}`, {
    token,
    signal,
  });
}

/**
 * Retrieves details for a specific session.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {number|string} sessionId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} ServiceSessionResponse
 */
export async function getSessionDetails(canteenId, counterId, sessionId, { token, signal } = {}) {
  return await api.get(`canteens/${canteenId}/counters/${counterId}/sessions/${sessionId}`, {
    token,
    signal,
  });
}

/**
 * Retrieves the active service session for a counter.
 * Resolves to null on 404 (no active session).
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object|null>} ServiceSessionResponse or null
 */
export async function getActiveSession(canteenId, counterId, { token, signal } = {}) {
  try {
    return await api.get(`canteens/${canteenId}/counters/${counterId}/sessions/active`, {
      token,
      signal,
    });
  } catch (err) {
    if (err.status === 404) {
      return null;
    }
    throw err;
  }
}

/**
 * Creates and activates a new service session for a counter.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} payload - { session_name: string }
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} ServiceSessionResponse (HTTP 201)
 */
export async function createServiceSession(canteenId, counterId, payload, { token, signal } = {}) {
  return await api.post(
    `canteens/${canteenId}/counters/${counterId}/sessions`,
    { session_name: payload.session_name.trim() },
    {
      token,
      signal,
    }
  );
}

/**
 * Closes an active service session.
 * Rejects if unfinished orders remain (HTTP 409).
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {number|string} sessionId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} ServiceSessionResponse (HTTP 200)
 */
export async function closeServiceSession(canteenId, counterId, sessionId, { token, signal } = {}) {
  return await api.patch(
    `canteens/${canteenId}/counters/${counterId}/sessions/${sessionId}/close`,
    null,
    {
      token,
      signal,
    }
  );
}

/**
 * Retrieves queue status and waiting metrics for a counter.
 * Resolves to null on 404.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object|null>} QueueStatusResponse or null
 */
export async function getQueueStatus(canteenId, counterId, { token, signal } = {}) {
  try {
    return await api.get(`canteens/${canteenId}/counters/${counterId}/queue`, {
      token,
      signal,
    });
  } catch (err) {
    if (err.status === 404) {
      return null;
    }
    throw err;
  }
}

/**
 * Retrieves paginated orders for a service session (Staff / Admin).
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {number|string} sessionId
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {string} [params.status] - Optional OrderStatus filter
 * @param {number} [params.page=1]
 * @param {number} [params.size=50]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<{ items: Array, total: number, page: number, size: number, pages: number }>}
 */
export async function listSessionOrders(canteenId, counterId, sessionId, { token, status, page = 1, size = 50, signal } = {}) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });

  if (status && status !== 'ALL') {
    queryParams.set('status', status);
  }

  return await api.get(
    `canteens/${canteenId}/counters/${counterId}/sessions/${sessionId}/orders?${queryParams.toString()}`,
    {
      token,
      signal,
    }
  );
}

/**
 * Audits unfinished (non-terminal) orders for a session before closure.
 * Returns breakdown and total count.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {number|string} sessionId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<{ unfinishedCount: number, breakdown: Object, isComplete: boolean }>}
 */
export async function getUnfinishedOrderSummary(canteenId, counterId, sessionId, { token, signal } = {}) {
  const nonTerminal = ['PENDING', 'PLACED', 'IN_PREPARATION', 'READY_FOR_PICKUP'];
  const breakdown = {
    PENDING: 0,
    PLACED: 0,
    IN_PREPARATION: 0,
    READY_FOR_PICKUP: 0,
  };

  try {
    // Fetch first page with size=100
    const res = await listSessionOrders(canteenId, counterId, sessionId, {
      token,
      page: 1,
      size: 100,
      signal,
    });

    const items = res.items || [];
    for (const order of items) {
      if (nonTerminal.includes(order.status)) {
        breakdown[order.status] = (breakdown[order.status] || 0) + 1;
      }
    }

    const unfinishedCount = Object.values(breakdown).reduce((a, b) => a + b, 0);
    return {
      unfinishedCount,
      breakdown,
      totalOrders: res.total ?? items.length,
      isComplete: true,
    };
  } catch (err) {
    return {
      unfinishedCount: 0,
      breakdown,
      totalOrders: 0,
      isComplete: false,
      error: err.message || 'Could not audit unfinished orders',
    };
  }
}

export const sessionService = {
  listCounterSessions,
  getSessionDetails,
  getActiveSession,
  createServiceSession,
  closeServiceSession,
  getQueueStatus,
  listSessionOrders,
  getUnfinishedOrderSummary,
};

export default sessionService;
