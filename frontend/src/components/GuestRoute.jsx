/**
 * Guest Route Guard for SQMS.
 *
 * Requirements:
 * 1. Restricts unauthenticated-only pages (e.g. /login, /register).
 * 2. If user is already authenticated, redirects them away from login/register
 *    to their appropriate role portal (or requested redirect destination).
 * 3. Awaits AuthContext restoration before deciding.
 */

import React from 'react';
import { Navigate, useLocation, Outlet } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { getPostLoginPath } from '../utils/authUtils.js';

export default function GuestRoute({ children }) {
  const { user, isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="auth-loading-screen">
        <div className="loading-spinner"></div>
        <p className="auth-loading-text">Verifying session...</p>
      </div>
    );
  }

  if (isAuthenticated && user) {
    // If the user had a previous target in navigation state, prefer it if sensible,
    // otherwise send to their primary role portal.
    const intendedDestination = location.state?.from?.pathname;
    const destination = getPostLoginPath(user.role, intendedDestination);
    return <Navigate to={destination} replace />;
  }

  return children ? children : <Outlet />;
}
