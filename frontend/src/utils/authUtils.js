/**
 * Authentication utilities and constants for SQMS.
 *
 * Provides:
 * - SessionStorage token persistence helpers.
 * - Backend UserRole constants.
 * - Role-to-portal default path mapping.
 * - Role authorization verification helper.
 */

export const STORAGE_KEY = 'access_token';

/**
 * Backend UserRole enum definitions matching app.models.enums.UserRole
 */
export const USER_ROLES = Object.freeze({
  CUSTOMER: 'CUSTOMER',
  STAFF: 'STAFF',
  CANTEEN_ADMIN: 'CANTEEN_ADMIN',
  SUPER_ADMIN: 'SUPER_ADMIN',
});

/**
 * Default route paths for each role portal.
 */
export const ROLE_DEFAULT_PATHS = Object.freeze({
  [USER_ROLES.CUSTOMER]: '/customer',
  [USER_ROLES.STAFF]: '/staff',
  [USER_ROLES.CANTEEN_ADMIN]: '/admin',
  [USER_ROLES.SUPER_ADMIN]: '/super-admin',
});

/**
 * Retrieves the stored JWT access token from sessionStorage.
 * @returns {string|null}
 */
export function getToken() {
  try {
    return sessionStorage.getItem(STORAGE_KEY);
  } catch (err) {
    console.error('Failed to read token from sessionStorage:', err);
    return null;
  }
}

/**
 * Persists the JWT access token in sessionStorage.
 * @param {string} token
 */
export function setToken(token) {
  try {
    if (token) {
      sessionStorage.setItem(STORAGE_KEY, token);
    } else {
      removeToken();
    }
  } catch (err) {
    console.error('Failed to save token to sessionStorage:', err);
  }
}

/**
 * Clears the stored JWT access token from sessionStorage.
 */
export function removeToken() {
  try {
    sessionStorage.removeItem(STORAGE_KEY);
  } catch (err) {
    console.error('Failed to remove token from sessionStorage:', err);
  }
}

/**
 * Returns the default dashboard path for a given user role.
 * @param {string} role
 * @returns {string}
 */
export function getRoleDefaultPath(role) {
  if (role && ROLE_DEFAULT_PATHS[role]) {
    return ROLE_DEFAULT_PATHS[role];
  }
  return '/';
}

/**
 * Selects the post-login destination while keeping canteen admins in their
 * administrator portal when they were redirected to sign-in from a staff URL.
 * @param {string} role
 * @param {string|undefined} intendedDestination
 * @returns {string}
 */
export function getPostLoginPath(role, intendedDestination) {
  const cameFromStaffPortal = intendedDestination === '/staff'
    || intendedDestination?.startsWith('/staff/');

  if (role === USER_ROLES.CANTEEN_ADMIN && cameFromStaffPortal) {
    return getRoleDefaultPath(role);
  }

  return intendedDestination || getRoleDefaultPath(role);
}

/**
 * Checks whether a user's role is included in allowed roles.
 * @param {string} role
 * @param {Array<string>} [allowedRoles]
 * @returns {boolean}
 */
export function isRoleAllowed(role, allowedRoles) {
  if (!allowedRoles || allowedRoles.length === 0) {
    return true;
  }
  return allowedRoles.includes(role);
}
