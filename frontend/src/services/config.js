/**
 * Application Configuration Module.
 * Validates and provides centralized access to frontend environment variables.
 */

function sanitizeUrl(url) {
  if (!url || typeof url !== 'string') return '';
  return url.trim().replace(/\/+$/, '');
}

const env = (typeof import.meta !== 'undefined' && import.meta.env) || (typeof process !== 'undefined' && process.env) || {};

const apiBaseUrl = sanitizeUrl(env.VITE_API_BASE_URL) || 'http://127.0.0.1:8000/api/v1';
const backendBaseUrl = sanitizeUrl(env.VITE_BACKEND_BASE_URL) || 'http://127.0.0.1:8000';
const wsBaseUrl = sanitizeUrl(env.VITE_WS_BASE_URL) || 'ws://127.0.0.1:8000/ws';

if (!env.VITE_API_BASE_URL) {
  console.warn(
    '[Config Warning] VITE_API_BASE_URL is not defined in the environment. Using fallback: ' + apiBaseUrl
  );
}

if (!env.VITE_BACKEND_BASE_URL) {
  console.warn(
    '[Config Warning] VITE_BACKEND_BASE_URL is not defined in the environment. Using fallback: ' + backendBaseUrl
  );
}

export const config = {
  apiBaseUrl,
  backendBaseUrl,
  wsBaseUrl,
};

export default config;
