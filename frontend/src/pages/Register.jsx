/**
 * Customer Registration Page for SQMS.
 *
 * Implements actual customer registration via AuthContext:
 * - Calls backend POST /api/v1/auth/register
 * - Validates schema requirements (full_name, email, password min 8 chars)
 * - Safely transmits optional phone_number
 * - Handles duplicate email conflicts (HTTP 409) and validation errors (HTTP 422)
 * - Navigates to /login upon successful account creation
 */

import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import AuthPageLayout from '../components/AuthPageLayout.jsx';

export default function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [phoneNumber, setPhoneNumber] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);
  const [successNotice, setSuccessNotice] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isSubmitting) return;

    setErrorMessage(null);
    setSuccessNotice(null);
    setFieldErrors({});

    const cleanName = fullName.trim();
    const cleanEmail = email.trim();
    const cleanPhone = phoneNumber.trim();

    // Client-side validations aligned with backend Pydantic schema
    if (!cleanName) {
      setErrorMessage('Full name is required and cannot be empty.');
      setFieldErrors({ fullName: 'Enter your full name.' });
      return;
    }

    if (!cleanEmail) {
      setErrorMessage('Email address is required.');
      setFieldErrors({ email: 'Enter your email address.' });
      return;
    }

    if (password.length < 8) {
      setErrorMessage('Password must be at least 8 characters long.');
      setFieldErrors({ password: 'Use at least 8 characters.' });
      return;
    }

    if (password.length > 128) {
      setErrorMessage('Password must not exceed 128 characters.');
      setFieldErrors({ password: 'Use no more than 128 characters.' });
      return;
    }

    if (password !== confirmPassword) {
      setErrorMessage('Passwords do not match.');
      setFieldErrors({ confirmPassword: 'Passwords do not match.' });
      return;
    }

    setIsSubmitting(true);
    try {
      await register({
        fullName: cleanName,
        email: cleanEmail,
        password,
        phoneNumber: cleanPhone || null,
      });

      setSuccessNotice('Account registered successfully! Redirecting to sign in...');
      setTimeout(() => {
        navigate('/login', { state: { registered: true } });
      }, 1200);
    } catch (err) {
      setErrorMessage(err.message || 'Registration failed. Please check your information.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <AuthPageLayout mode="register">
      <div className="auth-card">
        <div className="auth-header">
          <h1 className="auth-title">Create Customer Account</h1>
          <p className="auth-subtitle">Create an account to order and track your token</p>
        </div>

        {successNotice && (
          <div className="alert-notice alert-success" role="alert">
            {successNotice}
          </div>
        )}

        {errorMessage && (
          <div id="register-error" className="alert-notice alert-danger" role="alert">
            {errorMessage}
          </div>
        )}

        <form className="auth-form" onSubmit={handleSubmit} noValidate>
          <div className="form-group">
            <label htmlFor="reg-name">Full Name</label>
            <input
              id="reg-name"
              type="text"
              name="name"
              autoComplete="name"
              className="form-input"
              placeholder="Jane Doe"
              value={fullName}
              onChange={(e) => { setFullName(e.target.value); setFieldErrors((errors) => ({ ...errors, fullName: undefined })); }}
              disabled={isSubmitting}
              required
              aria-invalid={Boolean(fieldErrors.fullName)}
              aria-describedby={fieldErrors.fullName ? 'reg-name-error' : undefined}
            />
            {fieldErrors.fullName && <small id="reg-name-error" className="sqms-field-error">{fieldErrors.fullName}</small>}
          </div>

          <div className="form-group">
            <label htmlFor="reg-email">Email Address</label>
            <input
              id="reg-email"
              type="email"
              name="email"
              autoComplete="email"
              className="form-input"
              placeholder="jane@example.com"
              value={email}
              onChange={(e) => { setEmail(e.target.value); setFieldErrors((errors) => ({ ...errors, email: undefined })); }}
              disabled={isSubmitting}
              required
              aria-invalid={Boolean(fieldErrors.email)}
              aria-describedby={fieldErrors.email ? 'reg-email-error' : undefined}
            />
            {fieldErrors.email && <small id="reg-email-error" className="sqms-field-error">{fieldErrors.email}</small>}
          </div>

          <div className="form-group">
            <label htmlFor="reg-phone">Phone Number (Optional)</label>
            <input
              id="reg-phone"
              type="tel"
              name="tel"
              autoComplete="tel"
              className="form-input"
              placeholder="+1234567890"
              value={phoneNumber}
              onChange={(e) => setPhoneNumber(e.target.value)}
              disabled={isSubmitting}
            />
          </div>

          <div className="form-group">
            <div className="form-label-row">
              <label htmlFor="reg-password">Password (Min. 8 characters)</label>
              <button
                type="button"
                className="btn-toggle-password"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                aria-pressed={showPassword}
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
            <input
              id="reg-password"
              type={showPassword ? 'text' : 'password'}
              name="password"
              autoComplete="new-password"
              className="form-input"
              placeholder="••••••••"
              value={password}
              onChange={(e) => { setPassword(e.target.value); setFieldErrors((errors) => ({ ...errors, password: undefined, confirmPassword: undefined })); }}
              disabled={isSubmitting}
              required
              aria-invalid={Boolean(fieldErrors.password)}
              aria-describedby={fieldErrors.password ? 'reg-password-error' : undefined}
            />
            {fieldErrors.password && <small id="reg-password-error" className="sqms-field-error">{fieldErrors.password}</small>}
          </div>

          <div className="form-group">
            <label htmlFor="reg-confirm">Confirm Password</label>
            <input
              id="reg-confirm"
              type={showPassword ? 'text' : 'password'}
              name="confirmPassword"
              autoComplete="new-password"
              className="form-input"
              placeholder="••••••••"
              value={confirmPassword}
              onChange={(e) => { setConfirmPassword(e.target.value); setFieldErrors((errors) => ({ ...errors, confirmPassword: undefined })); }}
              disabled={isSubmitting}
              required
              aria-invalid={Boolean(fieldErrors.confirmPassword)}
              aria-describedby={fieldErrors.confirmPassword ? 'reg-confirm-error' : undefined}
            />
            {fieldErrors.confirmPassword && <small id="reg-confirm-error" className="sqms-field-error">{fieldErrors.confirmPassword}</small>}
          </div>

          <button
            type="submit"
            className="btn btn-primary btn-block"
            disabled={isSubmitting}
          >
            {isSubmitting ? 'Creating Account...' : 'Create Account'}
          </button>
        </form>

        <div className="auth-footer">
          <p>
            Already registered?{' '}
            <Link to="/login" className="auth-link">
              Sign In
            </Link>
          </p>
          <p className="mt-2">
            <Link to="/" className="text-muted text-xs">
              &larr; Back to Home
            </Link>
          </p>
        </div>
      </div>
    </AuthPageLayout>
  );
}
