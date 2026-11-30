/**
 * Authentication Service for SQMS.
 *
 * Interacts directly with the backend FastAPI authentication endpoints:
 * - POST /api/v1/auth/register (Customer Registration)
 * - POST /api/v1/auth/login (OAuth2 Password Grant Flow)
 * - GET /api/v1/auth/me (Current User Profile)
 */

import { api } from './api.js';

/**
 * Registers a new customer account.
 *
 * Backend contract:
 * - POST /api/v1/auth/register
 * - Payload: { email, password, full_name, phone_number? }
 * - Role is automatically assigned as CUSTOMER.
 * - Does not return an auth token (returns UserResponse).
 *
 * @param {Object} data
 * @param {string} data.email
 * @param {string} data.password
 * @param {string} data.fullName
 * @param {string} [data.phoneNumber]
 * @returns {Promise<Object>} UserResponse
 */
export async function registerUser({ email, password, fullName, phoneNumber }) {
  const payload = {
    email: email.trim().toLowerCase(),
    password,
    full_name: fullName.trim(),
  };

  if (phoneNumber && phoneNumber.trim()) {
    payload.phone_number = phoneNumber.trim();
  } else {
    payload.phone_number = null;
  }

  return await api.post('auth/register', payload);
}

/**
 * Authenticates user credentials via OAuth2 Password Bearer flow.
 *
 * Backend contract:
 * - POST /api/v1/auth/login
 * - Content-Type: application/x-www-form-urlencoded
 * - Fields: username (email), password
 * - Returns: { access_token, token_type }
 *
 * @param {Object} credentials
 * @param {string} credentials.email
 * @param {string} credentials.password
 * @returns {Promise<{ access_token: string, token_type: string }>}
 */
export async function loginUser({ email, password }) {
  const params = new URLSearchParams();
  params.append('username', email.trim().toLowerCase());
  params.append('password', password);

  return await api.post('auth/login', params, {
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded',
    },
  });
}

/**
 * Retrieves profile of the currently authenticated user.
 *
 * Backend contract:
 * - GET /api/v1/auth/me
 * - Header: Authorization: Bearer <access_token>
 * - Returns: UserResponse { id, email, full_name, phone_number, role, is_active, created_at }
 *
 * @param {string} token - The Bearer access token
 * @returns {Promise<Object>} UserResponse
 */
export async function getCurrentUser(token) {
  if (!token) {
    throw new Error('Access token is required to fetch current user profile');
  }

  return await api.get('auth/me', { token });
}

export const authService = {
  registerUser,
  loginUser,
  getCurrentUser,
};

export default authService;
