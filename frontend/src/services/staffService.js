/**
 * Staff Live Queue & Kitchen Order Fulfillment Service for SQMS.
 *
 * Implements Stage 9.9 Staff Operations:
 * - Counter discovery & active session lookup
 * - Atomic queue token advancement (serve-next) with optimistic concurrency check
 * - Kitchen order retrieval scoped to session and counter
 * - Forward order lifecycle transitions and cancellation
 */

import { api } from './api.js';
import { canteenService } from './canteenService.js';

/**
 * Retrieves canteens assigned to the authenticated staff member.
 * For STAFF / CANTEEN_ADMIN roles, the backend filters to assigned canteens.
 *
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Array>} List of CanteenResponse
 */
export async function getAssignedCanteens({ token, signal } = {}) {
  const response = await canteenService.listCanteens({ token, size: 50, signal });
  return response.items || [];
}

/**
 * Retrieves counters accessible to staff for the given canteen.
 * Backend filters by staff assignment (canteen-wide or specific counter).
 *
 * @param {number|string} canteenId
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Array>} List of CounterResponse
 */
export async function getAssignedCounters(canteenId, { token, signal } = {}) {
  const response = await canteenService.listCounters(canteenId, { token, size: 50, signal });
  return response.items || [];
}

/**
 * Retrieves the authenticated user's active staff assignments for a canteen.
 *
 * @param {number|string} canteenId
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Array>} List of StaffAssignmentResponse
 */
export async function getMyStaffAssignments(canteenId, { token, signal } = {}) {
  try {
    return await api.get(`canteens/${canteenId}/staff/me`, { token, signal });
  } catch (err) {
    if (err.status === 403 || err.status === 404) {
      return [];
    }
    throw err;
  }
}

/**
 * Retrieves paginated staff assignments for a canteen (Manager/Admin only).
 *
 * @param {number|string} canteenId
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {number} [params.page=1]
 * @param {number} [params.size=50]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<{ items: Array, total: number, page: number, size: number, pages: number }>}
 */
export async function listStaffAssignments(canteenId, { token, page = 1, size = 50, signal } = {}) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });
  return await api.get(`canteens/${canteenId}/staff?${queryParams.toString()}`, {
    token,
    signal,
  });
}

/**
 * Retrieves details for a specific staff assignment.
 *
 * @param {number|string} canteenId
 * @param {number|string} assignmentId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} StaffAssignmentResponse
 */
export async function getStaffAssignmentDetails(canteenId, assignmentId, { token, signal } = {}) {
  return await api.get(`canteens/${canteenId}/staff/${assignmentId}`, {
    token,
    signal,
  });
}

/**
 * Looks up an eligible staff candidate by exact email address.
 *
 * @param {number|string} canteenId
 * @param {string} email
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} StaffCandidateResponse
 */
export async function lookupStaffCandidate(canteenId, email, { token, signal } = {}) {
  const queryParams = new URLSearchParams({ email: email.trim() });
  return await api.get(`canteens/${canteenId}/staff/candidates?${queryParams.toString()}`, {
    token,
    signal,
  });
}

/**
 * Creates a new staff assignment under a canteen (Admin or Manager only).
 *
 * @param {number|string} canteenId
 * @param {Object} payload - { user_id: number, counter_id: number|null, staff_role: string }
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} StaffAssignmentResponse
 */
export async function createStaffAssignment(canteenId, payload, { token, signal } = {}) {
  return await api.post(`canteens/${canteenId}/staff`, payload, {
    token,
    signal,
  });
}

/**
 * Updates an existing staff assignment's role, counter, or active status.
 *
 * @param {number|string} canteenId
 * @param {number|string} assignmentId
 * @param {Object} payload - { counter_id?: number|null, staff_role?: string, is_active?: boolean }
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} StaffAssignmentResponse
 */
export async function updateStaffAssignment(canteenId, assignmentId, payload, { token, signal } = {}) {
  return await api.patch(`canteens/${canteenId}/staff/${assignmentId}`, payload, {
    token,
    signal,
  });
}

/**
 * Retrieves the active service session for a counter.
 * Returns null if no active session exists (HTTP 404 handled gracefully).
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [options]
 * @returns {Promise<Object|null>} ServiceSessionResponse or null
 */
export async function getActiveSession(canteenId, counterId, options = {}) {
  return await canteenService.getActiveSession(canteenId, counterId, options);
}

/**
 * Retrieves the current queue status and waiting count for a counter's active session.
 * Returns null if no active session exists.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [options]
 * @returns {Promise<Object|null>} QueueStatusResponse or null
 */
export async function getQueueStatus(canteenId, counterId, options = {}) {
  return await canteenService.getQueueStatus(canteenId, counterId, options);
}

/**
 * Advances the currently serving token for an active service session.
 * Enforces optimistic concurrency by sending expected_current_token.
 *
 * Backend Contract:
 * - URL: POST /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId/serve-next
 * - Body: { expected_current_token: number }
 * - Conflict 409 returned if expected token is stale, session inactive, or no tokens remaining.
 *
 * @param {Object} params
 * @param {number|string} params.canteenId
 * @param {number|string} params.counterId
 * @param {number|string} params.sessionId
 * @param {number} params.expectedCurrentToken
 * @param {string} [params.token]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Object>} Updated QueueStatusResponse
 */
export async function serveNext({
  canteenId,
  counterId,
  sessionId,
  expectedCurrentToken,
  token,
  signal,
}) {
  const endpoint = `canteens/${canteenId}/counters/${counterId}/sessions/${sessionId}/serve-next`;
  const payload = {
    expected_current_token: parseInt(expectedCurrentToken, 10),
  };

  return await api.post(endpoint, payload, {
    token,
    signal,
  });
}

/**
 * Retrieves paginated orders for a counter's service session.
 * Results are ordered oldest-first (created_at ASC, token_number ASC) for kitchen processing.
 *
 * Backend Contract:
 * - URL: GET /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId/orders
 * - Query Params: page, size, status
 *
 * @param {Object} params
 * @param {number|string} params.canteenId
 * @param {number|string} params.counterId
 * @param {number|string} params.sessionId
 * @param {number} [params.page=1]
 * @param {number} [params.size=50]
 * @param {string} [params.status] - Optional OrderStatus filter (e.g. 'PLACED', 'IN_PREPARATION')
 * @param {string} [params.token]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Object>} PaginatedResponse[OrderResponse] { items, total, page, size, pages }
 */
export async function listSessionOrders({
  canteenId,
  counterId,
  sessionId,
  page = 1,
  size = 50,
  status,
  token,
  signal,
}) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });

  if (status && status !== 'ALL') {
    queryParams.append('status', status);
  }

  const endpoint = `canteens/${canteenId}/counters/${counterId}/sessions/${sessionId}/orders?${queryParams.toString()}`;
  return await api.get(endpoint, {
    token,
    signal,
  });
}

/**
 * Retrieves details for a specific order in a service session.
 *
 * @param {Object} params
 * @param {number|string} params.canteenId
 * @param {number|string} params.counterId
 * @param {number|string} params.sessionId
 * @param {number|string} params.orderId
 * @param {string} [params.token]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Object>} OrderResponse
 */
export async function getSessionOrderDetails({
  canteenId,
  counterId,
  sessionId,
  orderId,
  token,
  signal,
}) {
  const endpoint = `canteens/${canteenId}/counters/${counterId}/sessions/${sessionId}/orders/${orderId}`;
  return await api.get(endpoint, {
    token,
    signal,
  });
}

/**
 * Transitions an order's lifecycle status within a service session.
 * Accessible by authorized staff (MANAGER or OPERATOR role).
 *
 * Backend Contract:
 * - URL: PATCH /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId/orders/:orderId/status
 * - Body: { status: string, cancellation_reason?: string }
 * - 409 Conflict returned if transition is invalid or order is in a terminal state.
 *
 * @param {Object} params
 * @param {number|string} params.canteenId
 * @param {number|string} params.counterId
 * @param {number|string} params.sessionId
 * @param {number|string} params.orderId
 * @param {string} params.status - New OrderStatus
 * @param {string} [params.cancellationReason] - Optional reason when status is CANCELLED
 * @param {string} [params.token]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Object>} Updated OrderResponse
 */
export async function updateStaffOrderStatus({
  canteenId,
  counterId,
  sessionId,
  orderId,
  status,
  cancellationReason,
  token,
  signal,
}) {
  const endpoint = `canteens/${canteenId}/counters/${counterId}/sessions/${sessionId}/orders/${orderId}/status`;
  const payload = {
    status,
    ...(cancellationReason && cancellationReason.trim()
      ? { cancellation_reason: cancellationReason.trim().slice(0, 255) }
      : {}),
  };

  return await api.patch(endpoint, payload, {
    token,
    signal,
  });
}

export const staffService = {
  getAssignedCanteens,
  getAssignedCounters,
  getMyStaffAssignments,
  listStaffAssignments,
  getStaffAssignmentDetails,
  lookupStaffCandidate,
  createStaffAssignment,
  updateStaffAssignment,
  getActiveSession,
  getQueueStatus,
  serveNext,
  listSessionOrders,
  getSessionOrderDetails,
  updateStaffOrderStatus,
};

export default staffService;
