/**
 * Backend Health Service.
 *
 * Provides functions to query the root /health and /health/db endpoints
 * on the backend server.
 */

import { apiRequest } from './api.js';
import { config } from './config.js';

/**
 * Checks general application health.
 * Endpoint: GET /health
 *
 * @param {Object} [options] - Optional fetch options (e.g. AbortSignal).
 * @returns {Promise<{ status: string }>}
 */
export async function checkAppHealth(options = {}) {
  return apiRequest('/health', {
    ...options,
    method: 'GET',
    baseUrl: config.backendBaseUrl,
  });
}

/**
 * Checks PostgreSQL database connectivity via the backend.
 * Endpoint: GET /health/db
 *
 * @param {Object} [options] - Optional fetch options (e.g. AbortSignal).
 * @returns {Promise<{ status: string, database: string }>}
 */
export async function checkDbHealth(options = {}) {
  return apiRequest('/health/db', {
    ...options,
    method: 'GET',
    baseUrl: config.backendBaseUrl,
  });
}
