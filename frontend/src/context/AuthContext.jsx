/**
 * Centralized Authentication Context & Provider for SQMS.
 *
 * Manages global authentication state:
 * - user: Current authenticated user profile or null
 * - token: JWT access token or null
 * - isAuthenticated: Boolean indicating if an active user session exists
 * - isLoading: Boolean indicating if token restoration is in progress
 * - login(): Authenticates credentials, fetches profile, and stores token in sessionStorage
 * - register(): Registers a new customer account
 * - logout(): Clears session storage and resets all auth state
 */

import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { authService } from '../services/authService.js';
import { getToken, setToken, removeToken } from '../utils/authUtils.js';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [token, setAuthToken] = useState(null);
  const [isLoading, setIsLoading] = useState(true);

  // Restore session from sessionStorage on initial load
  useEffect(() => {
    let isMounted = true;

    async function restoreSession() {
      const storedToken = getToken();
      if (!storedToken) {
        if (isMounted) {
          setIsLoading(false);
        }
        return;
      }

      try {
        const userProfile = await authService.getCurrentUser(storedToken);
        if (isMounted) {
          setUser(userProfile);
          setAuthToken(storedToken);
        }
      } catch (err) {
        // Token expired or invalid: purge storage
        console.warn('Session restoration failed; token invalid or expired.', err.message);
        removeToken();
        if (isMounted) {
          setUser(null);
          setAuthToken(null);
        }
      } finally {
        if (isMounted) {
          setIsLoading(false);
        }
      }
    }

    restoreSession();

    return () => {
      isMounted = false;
    };
  }, []);

  /**
   * Log in user using email and password.
   *
   * @param {string} email
   * @param {string} password
   * @returns {Promise<{ user: Object, token: string }>}
   */
  const login = useCallback(async (email, password) => {
    // 1. Perform OAuth2 login
    const tokenResponse = await authService.loginUser({ email, password });
    const accessToken = tokenResponse.access_token;

    // 2. Fetch full user profile
    const userProfile = await authService.getCurrentUser(accessToken);

    // 3. Persist token in sessionStorage
    setToken(accessToken);

    // 4. Update state
    setAuthToken(accessToken);
    setUser(userProfile);

    return { user: userProfile, token: accessToken };
  }, []);

  /**
   * Register a new customer user.
   *
   * @param {Object} userData
   * @param {string} userData.fullName
   * @param {string} userData.email
   * @param {string} userData.password
   * @param {string} [userData.phoneNumber]
   * @returns {Promise<Object>} UserResponse
   */
  const register = useCallback(async (userData) => {
    return await authService.registerUser(userData);
  }, []);

  /**
   * Log out user: clears state and sessionStorage.
   */
  const logout = useCallback(() => {
    removeToken();
    setUser(null);
    setAuthToken(null);
  }, []);

  const value = {
    user,
    token,
    isAuthenticated: !!user && !!token,
    isLoading,
    login,
    register,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

/**
 * Custom hook to consume the AuthContext.
 *
 * @returns {{
 *   user: Object|null,
 *   token: string|null,
 *   isAuthenticated: boolean,
 *   isLoading: boolean,
 *   login: Function,
 *   register: Function,
 *   logout: Function
 * }}
 */
export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}

export default AuthContext;
