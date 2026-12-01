/**
 * Canteen, Counter & Service Session Discovery Service for SQMS.
 *
 * Interacts with backend FastAPI endpoints:
 * - GET /api/v1/canteens (Paginated list of active canteens for customers)
 * - GET /api/v1/canteens/:canteenId (Canteen details)
 * - GET /api/v1/canteens/:canteenId/counters (Paginated list of counters)
 * - GET /api/v1/canteens/:canteenId/counters/:counterId (Counter details)
 * - GET /api/v1/canteens/:canteenId/counters/:counterId/sessions/active (Active session)
 * - GET /api/v1/canteens/:canteenId/counters/:counterId/queue (Active queue metrics)
 */

import { api } from './api.js';
import { listCategories, listMenuItems } from './menuService.js';
import { listStaffAssignments } from './staffService.js';
import { fetchAllPages, asyncPoolSettled } from './paginationUtils.js';

/**
 * Retrieves a paginated list of canteens accessible to the user.
 * (For CUSTOMER, backend automatically filters to active canteens only).
 *
 * @param {Object} [params]
 * @param {string} [params.token] - Optional explicit auth token
 * @param {number} [params.page=1] - Page number (1-indexed)
 * @param {number} [params.size=20] - Number of items per page
 * @param {AbortSignal} [params.signal] - Optional fetch abort signal
 * @returns {Promise<{ items: Array, total: number, page: number, size: number, pages: number }>}
 */
export async function listCanteens({ token, page = 1, size = 20, search, isActive, signal } = {}) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });
  if (search?.trim()) queryParams.set('search', search.trim());
  if (isActive !== undefined && isActive !== null) queryParams.set('is_active', String(isActive));

  return await api.get(`canteens?${queryParams.toString()}`, {
    token,
    signal,
  });
}

/** Creates a canteen (Super Admin only). */
export async function createCanteen(payload, { token, signal } = {}) {
  return await api.post('canteens', payload, { token, signal });
}

/** Updates canteen details or lifecycle status. */
export async function updateCanteen(canteenId, payload, { token, signal } = {}) {
  return await api.patch(`canteens/${canteenId}`, payload, { token, signal });
}

/**
 * Retrieves details for a specific canteen.
 *
 * @param {number|string} canteenId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} CanteenResponse
 */
export async function getCanteenDetails(canteenId, { token, signal } = {}) {
  return await api.get(`canteens/${canteenId}`, {
    token,
    signal,
  });
}

/**
 * Retrieves counters belonging to a canteen.
 *
 * @param {number|string} canteenId
 * @param {Object} [params]
 * @param {string} [params.token]
 * @param {number} [params.page=1]
 * @param {number} [params.size=50]
 * @param {AbortSignal} [params.signal]
 * @returns {Promise<{ items: Array, total: number, page: number, size: number, pages: number }>}
 */
export async function listCounters(canteenId, { token, page = 1, size = 50, signal } = {}) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });

  return await api.get(`canteens/${canteenId}/counters?${queryParams.toString()}`, {
    token,
    signal,
  });
}

/**
 * Retrieves details for a specific counter.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} CounterResponse
 */
export async function getCounterDetails(canteenId, counterId, { token, signal } = {}) {
  return await api.get(`canteens/${canteenId}/counters/${counterId}`, {
    token,
    signal,
  });
}

/**
 * Creates a new counter under a canteen (Admin or assigned Manager only).
 *
 * @param {number|string} canteenId
 * @param {Object} payload - { name: string, counter_number: number, is_active?: boolean }
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} CounterResponse
 */
export async function createCounter(canteenId, payload, { token, signal } = {}) {
  return await api.post(`canteens/${canteenId}/counters`, payload, {
    token,
    signal,
  });
}

/**
 * Updates an existing counter's details or active status (Admin or assigned Manager only).
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} payload - { name?: string, counter_number?: number, is_active?: boolean }
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} CounterResponse
 */
export async function updateCounter(canteenId, counterId, payload, { token, signal } = {}) {
  return await api.patch(`canteens/${canteenId}/counters/${counterId}`, payload, {
    token,
    signal,
  });
}

/**
 * Retrieves the currently active service session for a specific counter.
 * If no session is active, the backend returns HTTP 404, which this function
 * gracefully catches and resolves as null.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object|null>} ServiceSessionResponse or null if inactive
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
 * Lists sessions using the paginated counter endpoint. Customers are always
 * scoped to active sessions by the API; an empty result is returned as HTTP 200.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {string} [options.status]
 * @param {number} [options.page=1]
 * @param {number} [options.size=20]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} Paginated service sessions
 */
export async function listSessions(
  canteenId,
  counterId,
  { token, status, page = 1, size = 20, signal } = {}
) {
  const queryParams = new URLSearchParams({
    page: String(page),
    size: String(size),
  });
  if (status) queryParams.set('status', status);

  return await api.get(
    `canteens/${canteenId}/counters/${counterId}/sessions?${queryParams.toString()}`,
    { token, signal }
  );
}

/**
 * Retrieves queue status and waiting metrics for a counter's active session.
 * If no active session exists, the backend returns HTTP 404, which this function
 * gracefully catches and resolves as null.
 *
 * @param {number|string} canteenId
 * @param {number|string} counterId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object|null>} QueueStatusResponse or null if no queue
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
 * Higher-level discovery helper: Fetches a canteen's counters along with
 * their active session and queue metrics in parallel.
 *
 * @param {number|string} canteenId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<{ canteen: Object, counters: Array }>}
 */
export async function getCanteenDiscoveryData(canteenId, { token, signal } = {}) {
  // 1. Fetch canteen details and counter list concurrently
  const [canteen, counterPage] = await Promise.all([
    getCanteenDetails(canteenId, { token, signal }),
    listCounters(canteenId, { token, size: 50, signal }),
  ]);

  const rawCounters = counterPage.items || [];

  // 2. Fetch active session and queue status for each counter
  const countersWithStatus = await Promise.all(
    rawCounters.map(async (counter) => {
      try {
        const [session, queue] = await Promise.all([
          getActiveSession(canteenId, counter.id, { token, signal }),
          getQueueStatus(canteenId, counter.id, { token, signal }),
        ]);

        const isAcceptingOrders = Boolean(
          counter.is_active && session && session.status === 'ACTIVE'
        );

        return {
          ...counter,
          activeSession: session,
          queueStatus: queue,
          isAcceptingOrders,
        };
      } catch (err) {
        // If one counter's status lookup fails, return the counter with null session
        return {
          ...counter,
          activeSession: null,
          queueStatus: null,
          isAcceptingOrders: false,
        };
      }
    })
  );

  return {
    canteen,
    counters: countersWithStatus,
  };
}

/**
 * Updates a canteen's operational details or activation status (Manager/Admin only).
 *
 * @param {number|string} canteenId
 * @param {Object} payload - Fields to update (name, location, opening_time, closing_time, is_active)
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} CanteenResponse
 */
export async function updateCanteen(canteenId, payload, { token, signal } = {}) {
  return await api.patch(`canteens/${canteenId}`, payload, {
    token,
    signal,
  });
}

/**
 * Aggregates operational summary metrics for the Canteen Admin Dashboard.
 * Uses Promise.allSettled for failure isolation so that failures in one domain
 * do not prevent other metrics from rendering.
 *
 * @param {number|string} canteenId
 * @param {Object} [options]
 * @param {string} [options.token]
 * @param {AbortSignal} [options.signal]
 * @returns {Promise<Object>} DashboardSummaryMetrics
 */
export async function getCanteenDashboardSummary(canteenId, { token, signal } = {}) {
  // 1. Concurrently fetch domain collections with full pagination traversal and server totals
  const [countersSettled, categoriesSettled, menuItemsSettled, availableItemsSettled, staffSettled] =
    await Promise.allSettled([
      // Fetch all counter pages to ensure active counters, sessions, and waiting metrics are complete
      fetchAllPages(
        (page, size, sig) => listCounters(canteenId, { token, page, size, signal: sig }),
        { pageSize: 100, signal, throwOnPartialError: false }
      ),
      // Server-side total count for categories
      listCategories(canteenId, { token, size: 1, signal }),
      // Server-side total count for menu items
      listMenuItems(canteenId, { token, size: 1, signal }),
      // Server-side total count for available menu items
      api.get(`canteens/${canteenId}/items?is_available=true&page=1&size=1`, { token, signal }),
      // Fetch all staff pages to ensure accurate active staff count across any number of assignments
      fetchAllPages(
        (page, size, sig) => listStaffAssignments(canteenId, { token, page, size, signal: sig }),
        { pageSize: 100, signal, throwOnPartialError: false }
      ),
    ]);

  const errors = {};

  // Counters
  let totalCounters = null;
  let activeCounters = null;
  let counterItems = [];
  if (countersSettled.status === 'fulfilled') {
    const res = countersSettled.value;
    totalCounters = res.total ?? 0;
    counterItems = res.items || [];
    activeCounters = counterItems.filter((c) => c.is_active).length;
    if (res.isPartial) {
      errors.counters = 'Counter list partially retrieved; subsequent page failed to load.';
    }
  } else {
    errors.counters = countersSettled.reason?.message || 'Failed to load counters';
  }

  // Categories (using response.total from backend)
  let totalCategories = null;
  if (categoriesSettled.status === 'fulfilled') {
    totalCategories = categoriesSettled.value.total ?? 0;
  } else {
    errors.categories = categoriesSettled.reason?.message || 'Failed to load categories';
  }

  // Menu items total (using response.total from backend)
  let totalMenuItems = null;
  if (menuItemsSettled.status === 'fulfilled') {
    totalMenuItems = menuItemsSettled.value.total ?? 0;
  } else {
    errors.menuItems = menuItemsSettled.reason?.message || 'Failed to load menu items';
  }

  // Available items total (using response.total from backend)
  let availableMenuItems = null;
  if (availableItemsSettled.status === 'fulfilled') {
    availableMenuItems = availableItemsSettled.value.total ?? 0;
  } else {
    errors.availableMenuItems = availableItemsSettled.reason?.message || 'Failed to load available items';
  }

  // Staff assignments (fetching all pages for accurate active assignment count)
  let totalStaffAssignments = null;
  let activeStaffAssignments = null;
  if (staffSettled.status === 'fulfilled') {
    const res = staffSettled.value;
    totalStaffAssignments = res.total ?? 0;
    const staffList = res.items || [];
    activeStaffAssignments = staffList.filter((s) => s.is_active).length;
    if (res.isPartial) {
      errors.staff = 'Staff roster partially retrieved; subsequent page failed to load.';
    }
  } else {
    const status = staffSettled.reason?.status;
    if (status === 403) {
      errors.staff = 'Permission required (MANAGER role needed to view staff assignments)';
    } else {
      errors.staff = staffSettled.reason?.message || 'Failed to load staff roster';
    }
  }

  // 2. Query active sessions and queue metrics across active counters with bounded concurrency (5 concurrent requests)
  let activeSessionsCount = null;
  let totalWaitingOrders = null;

  if (countersSettled.status === 'fulfilled') {
    const activeCounterList = counterItems.filter((c) => c.is_active);
    let queueErrorsCount = 0;
    activeSessionsCount = 0;
    totalWaitingOrders = 0;

    if (activeCounterList.length > 0) {
      const queueSettled = await asyncPoolSettled(5, activeCounterList, async (ctr) => {
        const [session, queue] = await Promise.all([
          getActiveSession(canteenId, ctr.id, { token, signal }),
          getQueueStatus(canteenId, ctr.id, { token, signal }),
        ]);
        return { session, queue };
      });

      for (const res of queueSettled) {
        if (res.status === 'fulfilled') {
          const { session, queue } = res.value;
          if (session && session.status === 'ACTIVE') {
            activeSessionsCount++;
          }
          if (queue && typeof queue.waiting_count === 'number') {
            totalWaitingOrders += queue.waiting_count;
          }
        } else {
          queueErrorsCount++;
        }
      }

      if (queueErrorsCount > 0) {
        errors.queueMetrics = `Failed to retrieve queue metrics for ${queueErrorsCount} active counter(s).`;
        if (queueErrorsCount === activeCounterList.length) {
          activeSessionsCount = null;
          totalWaitingOrders = null;
        }
      }
    }
  } else {
    errors.queueMetrics = 'Cannot retrieve session or queue metrics because counters failed to load.';
  }

  return {
    totalCounters,
    activeCounters,
    activeSessionsCount,
    totalStaffAssignments,
    activeStaffAssignments,
    totalCategories,
    totalMenuItems,
    availableMenuItems,
    totalWaitingOrders,
    errors,
    lastRefreshedAt: new Date().toISOString(),
  };
}

export const canteenService = {
  listCanteens,
  getCanteenDetails,
  listCounters,
  getCounterDetails,
  createCounter,
  updateCounter,
  getActiveSession,
  listSessions,
  getQueueStatus,
  getCanteenDiscoveryData,
  updateCanteen,
  getCanteenDashboardSummary,
};

export default canteenService;
