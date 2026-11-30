/**
 * Protected Route Guard for SQMS.
 *
 * Requirements:
 * 1. Checks authentication status from AuthContext.
 * 2. Displays a clean loading state while authentication restoration is in flight
 *    (preventing any unauthorized flash of protected layout content).
 * 3. Redirects unauthenticated users to /login, preserving the attempted location in navigation state.
 * 4. Enforces role-based authorization: if user role does not match allowedRoles,
 *    redirects them to their authorized role portal or root.
 * 5. Never relies on untrusted local storage for authorization; utilizes validated user profile.
 */

import React from 'react';
import { Navigate, useLocation, Outlet } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { getRoleDefaultPath, isRoleAllowed } from '../utils/authUtils.js';

export default function ProtectedRoute({ allowedRoles, children }) {
  const { user, isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  // 1. Loading state during session restoration
  if (isLoading) {
    return (
      <div className="auth-loading-screen">
        <div className="loading-spinner"></div>
        <p className="auth-loading-text">Verifying security credentials...</p>
      </div>
    );
  }

  // 2. Unauthenticated: redirect to login with return path
  if (!isAuthenticated || !user) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  // 3. Role authorization check
  if (allowedRoles && allowedRoles.length > 0 && !isRoleAllowed(user.role, allowedRoles)) {
    // Authenticated user attempting to access a route outside their role boundary
    const authorizedPath = getRoleDefaultPath(user.role);
    return <Navigate to={authorizedPath} replace />;
  }

  // 4. Authorized: render child routes or component
  return children ? children : <Outlet />;
}
