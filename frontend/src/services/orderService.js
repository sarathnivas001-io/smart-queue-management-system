/**
 * Order Placement, Retrieval & Lifecycle Service for SQMS.
 *
 * Interacts with backend FastAPI endpoints:
 * - POST /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId/orders
 *   (Transactional order creation with Idempotency-Key header)
 * - GET /api/v1/orders/:orderId (Customer order detail)
 * - GET /api/v1/orders/me (Customer order history)
 * - POST /api/v1/orders/:orderId/cancel (Customer order cancellation)
 * - POST /api/v1/ws/ticket (Short-lived WebSocket authentication ticket)
 */

import { api } from './api.js';

/**
 * Generates a standard UUIDv4 or collision-resistant random string
 * for the Idempotency-Key header.
 *
 * @returns {string} Max 100 characters
 */
export function generateIdempotencyKey() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `sqms_${Date.now()}_${Math.random().toString(36).substring(2, 12)}`;
}

/**
 * Creates a new customer order with atomic token allocation and idempotency protection.
 *
 * Backend Contract:
 * - URL: POST /api/v1/canteens/:canteenId/counters/:counterId/sessions/:sessionId/orders
 * - Header: Idempotency-Key: <key>
 * - Body: { items: [{ menu_item_id, quantity, confirmed_unit_price, notes }], special_instructions }
 * - `confirmed_unit_price` is the customer's confirmation value; the backend compares it with
 *   PostgreSQL and still calculates the authoritative order total from the server price.
 *
 * @param {Object} params
 * @param {number|string} params.canteenId
 * @param {number|string} params.counterId
 * @param {number|string} params.sessionId
 * @param {Object} params.orderData
 * @param {Array<{ menu_item_id: number, quantity: number, confirmed_unit_price: number|string, notes?: string }>} params.orderData.items
 * @param {string} [params.orderData.special_instructions]
 * @param {string} params.idempotencyKey - Required UUID / key (reused for identical retries)
 * @param {string} [params.token] - Bearer access token
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Object>} OrderResponse; each item uses unit_price and subtotal decimal strings; is_replayed identifies idempotent replay.
 */
export async function createOrder({
  canteenId,
  counterId,
  sessionId,
  orderData,
  idempotencyKey,
  token,
  signal,
}) {
  if (!idempotencyKey || !idempotencyKey.trim()) {
    throw new Error('Idempotency key is required for order submission.');
  }

  // Format payload according to OrderCreate schema
  const payload = {
    items: (orderData.items || []).map((item) => {
      const confirmedPrice = Number(item.confirmed_unit_price);
      if (!Number.isFinite(confirmedPrice) || confirmedPrice < 0) {
        throw new Error('A valid customer-confirmed unit price is required for every order item.');
      }

      return {
        menu_item_id: parseInt(item.menu_item_id, 10),
        quantity: parseInt(item.quantity, 10),
        confirmed_unit_price: confirmedPrice.toFixed(2),
        notes: item.notes && item.notes.trim() ? item.notes.trim().slice(0, 255) : null,
      };
    }),
    special_instructions:
      orderData.special_instructions && orderData.special_instructions.trim()
        ? orderData.special_instructions.trim().slice(0, 255)
        : null,
  };

  const endpoint = `canteens/${canteenId}/counters/${counterId}/sessions/${sessionId}/orders`;

  return await api.post(endpoint, payload, {
    token,
    signal,
    headers: {
      'Idempotency-Key': idempotencyKey.trim(),
    },
  });
}

/**
 * Retrieves details for a specific customer order.
 * Strictly validated by the backend to belong to the authenticated caller.
 *
 * @param {number|string} orderId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} OrderResponse
 */
export async function getOrderDetails(orderId, { token, signal } = {}) {
  return await api.get(`orders/${orderId}`, {
    token,
    signal,
  });
}

/**
 * Retrieves customer's paginated order history.
 *
 * Backend supports:
 * - page: 1-indexed page number
 * - size: items per page (1-100)
 * - status: optional OrderStatus enum filter
 *
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {number} [params.page=1]
 * @param {number} [params.size=20]
 * @param {string} [params.status] - Optional OrderStatus filter
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<Object>} PaginatedResponse[OrderResponse] { items, total, page, size, pages }
 */
export async function listMyOrders({ token, page = 1, size = 20, status, signal } = {}) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });

  if (status) {
    queryParams.append('status', status);
  }

  return await api.get(`orders/me?${queryParams.toString()}`, {
    token,
    signal,
  });
}

// Alias for semantic flexibility
export const getMyOrders = listMyOrders;

/**
 * Cancels a customer's order while in PENDING or PLACED status.
 *
 * @param {number|string} orderId
 * @param {Object} [options]
 * @param {string} [options.cancellationReason]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} OrderResponse
 */
export async function cancelOrder(orderId, { cancellationReason, token, signal } = {}) {
  const payload = cancellationReason ? { cancellation_reason: cancellationReason.trim() } : {};
  return await api.post(`orders/${orderId}/cancel`, payload, {
    token,
    signal,
  });
}

/**
 * Obtains a short-lived, single-use signed WebSocket ticket (valid for 60 seconds).
 *
 * @param {Object} [options]
 * @param {string} [options.token] - Bearer access token
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<{ ticket: string, expires_in: number }>}
 */
export async function getWebSocketTicket({ token, signal } = {}) {
  return await api.post('ws/ticket', {}, {
    token,
    signal,
  });
}

export const orderService = {
  generateIdempotencyKey,
  createOrder,
  getOrderDetails,
  listMyOrders,
  getMyOrders,
  cancelOrder,
  getWebSocketTicket,
};

export default orderService;
