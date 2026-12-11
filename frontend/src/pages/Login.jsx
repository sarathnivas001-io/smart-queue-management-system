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
import { getPostLoginPath } from '../utils/authUtils.js';
import AuthPageLayout from '../components/AuthPageLayout.jsx';
import AppIcon from '../components/AppIcon.jsx';

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});

  // Check if we arrived here from a registration or protected redirect
  const registrationSuccess = location.state?.registered;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isSubmitting) return;

    setErrorMessage(null);
    setFieldErrors({});
    const cleanEmail = email.trim();

    if (!cleanEmail || !password) {
      setErrorMessage('Please provide both your email address and password.');
      setFieldErrors({
        ...(!cleanEmail ? { email: 'Enter your email address.' } : {}),
        ...(!password ? { password: 'Enter your password.' } : {}),
      });
      return;
    }

    setIsSubmitting(true);
    try {
      const { user } = await login(cleanEmail, password);

      // Determine redirection destination
      const intendedDestination = location.state?.from?.pathname;
      const destination = getPostLoginPath(user.role, intendedDestination);

      navigate(destination, { replace: true });
    } catch (err) {
      setErrorMessage(err.message || 'Login failed. Please check your credentials.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <AuthPageLayout mode="login">
      <div className="auth-card">
        <div className="auth-header">
          <h1 className="auth-title">Sign in</h1>
        </div>

        {registrationSuccess && (
          <div className="alert-notice alert-success" role="alert">
            Account created successfully! Please sign in with your email and password.
          </div>
        )}

        {errorMessage && (
          <div id="login-error" className="alert-notice alert-danger" role="alert">
            {errorMessage}
          </div>
        )}

        <form className="auth-form" onSubmit={handleSubmit} noValidate>
          <div className="form-group">
            <label htmlFor="login-email">Email</label>
            <input
              id="login-email"
              type="email"
              name="email"
              autoComplete="email"
              className="form-input"
              placeholder="user@example.com"
              value={email}
              onChange={(e) => { setEmail(e.target.value); setFieldErrors((errors) => ({ ...errors, email: undefined })); }}
              disabled={isSubmitting}
              required
              aria-invalid={Boolean(fieldErrors.email)}
              aria-describedby={fieldErrors.email ? 'login-email-error' : undefined}
            />
            {fieldErrors.email && <small id="login-email-error" className="sqms-field-error">{fieldErrors.email}</small>}
          </div>

          <div className="form-group">
            <label htmlFor="login-password">Password</label>
            <div className="sqms-password-input-wrap">
              <input
                id="login-password"
                type={showPassword ? 'text' : 'password'}
                name="password"
                autoComplete="current-password"
                className="form-input sqms-password-input"
                value={password}
                onChange={(e) => { setPassword(e.target.value); setFieldErrors((errors) => ({ ...errors, password: undefined })); }}
                disabled={isSubmitting}
                required
                aria-invalid={Boolean(fieldErrors.password)}
                aria-describedby={fieldErrors.password ? 'login-password-error' : undefined}
              />
              <button
                type="button"
                className="sqms-password-toggle"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                aria-pressed={showPassword}
              >
                <AppIcon name={showPassword ? 'eyeOff' : 'eye'} size={18} />
              </button>
            </div>
            {fieldErrors.password && <small id="login-password-error" className="sqms-field-error">{fieldErrors.password}</small>}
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
            New here?{' '}
            <Link to="/register" className="auth-link">
              Create account
            </Link>
          </p>
        </div>
      </div>
    </AuthPageLayout>
  );
}
