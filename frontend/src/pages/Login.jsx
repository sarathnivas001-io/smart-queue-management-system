/**
 * User Login Page for SQMS.
 *
 * Implements real backend authentication via AuthContext:
 * - OAuth2 password flow (/api/v1/auth/login).
 * - Automatic user profile retrieval (/api/v1/auth/me).
 * - Error handling with backend message display.
 * - Loading states to prevent duplicate submissions.
 * - Show/Hide password toggle.
 * - Dynamic redirection to originally requested path or role default portal.
 */

import React, { useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { getRoleDefaultPath } from '../utils/authUtils.js';

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);

  // Check if we arrived here from a registration or protected redirect
  const registrationSuccess = location.state?.registered;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isSubmitting) return;

    setErrorMessage(null);
    const cleanEmail = email.trim();

    if (!cleanEmail || !password) {
      setErrorMessage('Please provide both your email address and password.');
      return;
    }

    setIsSubmitting(true);
    try {
      const { user } = await login(cleanEmail, password);

      // Determine redirection destination
      const intendedDestination = location.state?.from?.pathname;
      const destination = intendedDestination || getRoleDefaultPath(user.role);

      navigate(destination, { replace: true });
    } catch (err) {
      setErrorMessage(err.message || 'Login failed. Please check your credentials.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-header">
          <span className="auth-logo">⚡</span>
          <h2 className="auth-title">Sign In to SQMS</h2>
          <p className="auth-subtitle">Enter your credentials to access your portal</p>
        </div>

        {registrationSuccess && (
          <div className="alert-notice alert-success" role="alert">
            Account created successfully! Please sign in with your email and password.
          </div>
        )}

        {errorMessage && (
          <div className="alert-notice alert-danger" role="alert">
            {errorMessage}
          </div>
        )}

        <form className="auth-form" onSubmit={handleSubmit} noValidate>
          <div className="form-group">
            <label htmlFor="login-email">Email Address</label>
            <input
              id="login-email"
              type="email"
              name="email"
              autoComplete="email"
              className="form-input"
              placeholder="user@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={isSubmitting}
              required
            />
          </div>

          <div className="form-group">
            <div className="form-label-row">
              <label htmlFor="login-password">Password</label>
              <button
                type="button"
                className="btn-toggle-password"
                onClick={() => setShowPassword((prev) => !prev)}
                tabIndex="-1"
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
            <input
              id="login-password"
              type={showPassword ? 'text' : 'password'}
              name="password"
              autoComplete="current-password"
              className="form-input"
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={isSubmitting}
              required
            />
          </div>

          <button
            type="submit"
            className="btn btn-primary btn-block"
            disabled={isSubmitting}
          >
            {isSubmitting ? 'Signing In...' : 'Sign In'}
          </button>
        </form>

        <div className="auth-footer">
          <p>
            Do not have an account?{' '}
            <Link to="/register" className="auth-link">
              Create Customer Account
            </Link>
          </p>
          <p className="mt-2">
            <Link to="/" className="text-muted text-xs">
              &larr; Back to Home
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
