/**
 * Menu Categories and Food Items Service for SQMS.
 *
 * Interacts with backend FastAPI endpoints:
 * - GET /api/v1/canteens/:canteenId/categories (List categories)
 * - GET /api/v1/canteens/:canteenId/categories/:categoryId (Category details)
 * - POST /api/v1/canteens/:canteenId/categories (Create category)
 * - PATCH /api/v1/canteens/:canteenId/categories/:categoryId (Update category)
 * - GET /api/v1/canteens/:canteenId/items (List menu items scoped by canteen, counter, category, and availability)
 * - GET /api/v1/canteens/:canteenId/items/:itemId (Menu item details)
 * - POST /api/v1/canteens/:canteenId/items (Create menu item)
 * - PATCH /api/v1/canteens/:canteenId/items/:itemId (Update menu item)
 */

import { api } from './api.js';

/**
 * Retrieves a paginated list of menu categories for a canteen.
 * (For CUSTOMER, the backend automatically restricts results to active categories).
 *
 * @param {number|string} canteenId
 * @param {Object} [params]
 * @param {string} [params.token] - Optional Bearer token
 * @param {number} [params.page=1]
 * @param {number} [params.size=50]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<{ items: Array, total: number, page: number, size: number, pages: number }>}
 */
export async function listCategories(canteenId, { token, page = 1, size = 50, signal } = {}) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });

  return await api.get(`canteens/${canteenId}/categories?${queryParams.toString()}`, {
    token,
    signal,
  });
}

/**
 * Retrieves details for a specific menu category.
 *
 * @param {number|string} canteenId
 * @param {number|string} categoryId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} CategoryResponse
 */
export async function getCategoryDetails(canteenId, categoryId, { token, signal } = {}) {
  return await api.get(`canteens/${canteenId}/categories/${categoryId}`, {
    token,
    signal,
  });
}

/**
 * Creates a new category under the specified canteen.
 *
 * @param {number|string} canteenId
 * @param {Object} payload - { name: string, display_order?: number, is_active?: boolean }
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} CategoryResponse
 */
export async function createCategory(canteenId, payload, { token, signal } = {}) {
  return await api.post(`canteens/${canteenId}/categories`, payload, {
    token,
    signal,
  });
}

/**
 * Updates an existing category under the specified canteen.
 *
 * @param {number|string} canteenId
 * @param {number|string} categoryId
 * @param {Object} payload - { name?: string, display_order?: number, is_active?: boolean }
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} CategoryResponse
 */
export async function updateCategory(canteenId, categoryId, payload, { token, signal } = {}) {
  return await api.patch(`canteens/${canteenId}/categories/${categoryId}`, payload, {
    token,
    signal,
  });
}

/**
 * Retrieves paginated menu items for a canteen, optionally filtered by counter, category, and availability.
 * (For CUSTOMER, the backend strictly returns items where item, category, counter, and canteen are active/available).
 *
 * @param {number|string} canteenId
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {number|string} [params.counterId] - Filter by counter ID
 * @param {number|string} [params.categoryId] - Filter by category ID
 * @param {boolean} [params.isAvailable] - Filter by availability (Staff/Admin only)
 * @param {number} [params.page=1]
 * @param {number} [params.size=50]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<{ items: Array, total: number, page: number, size: number, pages: number }>}
 */
export async function listMenuItems(
  canteenId,
  { token, counterId, categoryId, isAvailable, page = 1, size = 50, signal } = {}
) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });

  if (counterId !== undefined && counterId !== null && counterId !== '') {
    queryParams.append('counter_id', String(counterId));
  }

  if (categoryId !== undefined && categoryId !== null && categoryId !== '') {
    queryParams.append('category_id', String(categoryId));
  }

  if (isAvailable !== undefined && isAvailable !== null && isAvailable !== '') {
    queryParams.append('is_available', String(isAvailable));
  }

  return await api.get(`canteens/${canteenId}/items?${queryParams.toString()}`, {
    token,
    signal,
  });
}

/**
 * Retrieves details for a specific menu item.
 *
 * @param {number|string} canteenId
 * @param {number|string} itemId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} MenuItemResponse
 */
export async function getMenuItemDetails(canteenId, itemId, { token, signal } = {}) {
  return await api.get(`canteens/${canteenId}/items/${itemId}`, {
    token,
    signal,
  });
}

/**
 * Creates a new menu item under the specified canteen.
 *
 * @param {number|string} canteenId
 * @param {Object} payload - MenuItemCreate
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} MenuItemResponse
 */
export async function createMenuItem(canteenId, payload, { token, signal } = {}) {
  return await api.post(`canteens/${canteenId}/items`, payload, {
    token,
    signal,
  });
}

/**
 * Updates an existing menu item under the specified canteen.
 *
 * @param {number|string} canteenId
 * @param {number|string} itemId
 * @param {Object} payload - MenuItemUpdate
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} MenuItemResponse
 */
export async function updateMenuItem(canteenId, itemId, payload, { token, signal } = {}) {
  return await api.patch(`canteens/${canteenId}/items/${itemId}`, payload, {
    token,
    signal,
  });
}

export const menuService = {
  listCategories,
  getCategoryDetails,
  createCategory,
  updateCategory,
  listMenuItems,
  getMenuItemDetails,
  createMenuItem,
  updateMenuItem,
};

export default menuService;
