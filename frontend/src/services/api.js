/**
 * Reusable API Client for SQMS.
 *
 * Implements a robust fetch wrapper supporting:
 * - Configurable base URLs (defaults to config.apiBaseUrl).
 * - Automatic Content-Type and Accept JSON headers.
 * - Future-proof Authorization header injection.
 * - HTTP status parsing, non-JSON response safety, and network error handling.
 */

import { config } from './config.js';

export class ApiError extends Error {
  constructor(message, status = 0, data = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

/**
 * Core HTTP request handler.
 *
 * @param {string} endpoint - Path relative to baseUrl, or full URL.
 * @param {Object} options - Request options.
 * @param {string} [options.method='GET'] - HTTP method.
 * @param {Object|string} [options.body] - Request payload.
 * @param {Object} [options.headers] - Custom request headers.
 * @param {string} [options.baseUrl] - Base URL override.
 * @param {string} [options.token] - Optional Bearer token for future auth.
 * @returns {Promise<any>} - Resolves with parsed JSON or text, or null for 204.
 */
export async function apiRequest(endpoint, options = {}) {
  const {
    method = 'GET',
    body,
    headers = {},
    baseUrl = config.apiBaseUrl,
    token,
    signal,
    ...restOptions
  } = options;

  // Build target URL
  let url;
  if (/^https?:\/\//i.test(endpoint)) {
    url = endpoint;
  } else {
    const cleanBase = baseUrl.replace(/\/+$/, '');
    const cleanPath = endpoint.replace(/^\/+/, '');
    url = `${cleanBase}/${cleanPath}`;
  }

  // Build headers
  const reqHeaders = {
    Accept: 'application/json',
    ...headers,
  };

  if (token) {
    reqHeaders['Authorization'] = `Bearer ${token}`;
  }

  let reqBody = body;
  if (body !== undefined && body !== null) {
    if (body instanceof URLSearchParams) {
      reqHeaders['Content-Type'] = 'application/x-www-form-urlencoded';
      reqBody = body.toString();
    } else if (typeof body === 'object' && !(body instanceof FormData) && !(body instanceof Blob)) {
      if (reqHeaders['Content-Type'] === 'application/x-www-form-urlencoded') {
        reqBody = new URLSearchParams(body).toString();
      } else {
        reqHeaders['Content-Type'] = 'application/json';
        reqBody = JSON.stringify(body);
      }
    }
  }

  let response;
  try {
    response = await fetch(url, {
      method,
      headers: reqHeaders,
      body: reqBody,
      signal,
      ...restOptions,
    });
  } catch (err) {
    if (err.name === 'AbortError') {
      throw err;
    }
    throw new ApiError(
      `Network error: Unable to connect to server at ${url}. Please verify the backend service is running.`,
      0,
      { originalError: err.message }
    );
  }

  // 204 No Content
  if (response.status === 204) {
    return null;
  }

  // Parse response
  let responseData = null;
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    try {
      responseData = await response.json();
    } catch {
      responseData = null;
    }
  } else {
    try {
      responseData = await response.text();
    } catch {
      responseData = null;
    }
  }

  if (!response.ok) {
    let errorMessage = `HTTP ${response.status} ${response.statusText}`;
    if (responseData && typeof responseData === 'object') {
      if (typeof responseData.detail === 'string') {
        errorMessage = responseData.detail;
      } else if (Array.isArray(responseData.detail)) {
        errorMessage = responseData.detail.map((d) => d.msg || JSON.stringify(d)).join(', ');
      } else if (responseData.message) {
        errorMessage = responseData.message;
      }
    } else if (typeof responseData === 'string' && responseData.trim()) {
      errorMessage = responseData.slice(0, 150);
    }

    throw new ApiError(errorMessage, response.status, responseData);
  }

  return responseData;
}

export const api = {
  request: apiRequest,
  get: (endpoint, options = {}) => apiRequest(endpoint, { ...options, method: 'GET' }),
  post: (endpoint, body, options = {}) => apiRequest(endpoint, { ...options, method: 'POST', body }),
  put: (endpoint, body, options = {}) => apiRequest(endpoint, { ...options, method: 'PUT', body }),
  patch: (endpoint, body, options = {}) => apiRequest(endpoint, { ...options, method: 'PATCH', body }),
  delete: (endpoint, options = {}) => apiRequest(endpoint, { ...options, method: 'DELETE' }),
};

export default api;
