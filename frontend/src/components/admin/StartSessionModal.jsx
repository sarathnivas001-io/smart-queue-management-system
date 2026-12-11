/**
 * StartSessionModal Component.
 *
 * Implements Stage 9.10.6 Task 17:
 * - Creates a new service session under POST /api/v1/canteens/:canteenId/counters/:counterId/sessions.
 * - Form inputs: Eligible counter selector, Session name (required, 1-100 chars).
 * - Only counters where administrator has MANAGER authority and no active session are eligible.
 * - Displays initial token initialization behavior (last_token_number = 0, current_serving_token = 0).
 * - Duplicate submission prevention, field validation, and HTTP 409 conflict handling.
 * - Focus management, Escape key support, and canteen binding invalidation safety.
 */

import React, { useState, useEffect, useRef, useMemo } from 'react';
import ModalShell from '../ModalShell.jsx';
import AppIcon from '../AppIcon.jsx';

function displayCounterName(counter) {
  if (!counter?.name) return '';
  const prefix = new RegExp(`^Counter\\s*#?\\s*${counter.counter_number}\\s*[-–—:]?\\s*`, 'i');
  return counter.name.replace(prefix, '') || counter.name;
}
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';
import { sessionService } from '../../services/sessionService.js';

export default function StartSessionModal({
  isOpen,
  onClose,
  onSuccess,
  canteenId,
  counters = [],
  initialCounterId = null,
}) {
  const { token } = useAuth();
  const { canManageCounter, selectedCanteen } = useAdmin();

  // Eligible counters: must be active, managed by admin, and not currently have an active session
  const eligibleCounters = useMemo(() => {
    return counters.filter((c) => {
      const isManaged = canManageCounter(c.id);
      const isEligible = c.is_active && (!c.activeSession || c.activeSession.status !== 'ACTIVE');
      return isManaged && isEligible;
    });
  }, [counters, canManageCounter]);

  // Form Fields
  const [selectedCounterId, setSelectedCounterId] = useState('');
  const [sessionName, setSessionName] = useState('');

  // Status & Validation
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);

  const nameInputRef = useRef(null);
  const boundCanteenIdRef = useRef(canteenId);

  // Initialize or reset state on modal open
  useEffect(() => {
    if (isOpen) {
      boundCanteenIdRef.current = canteenId;
      setSessionName('');
      setErrors({});
      setSubmitError(null);
      setIsSubmitting(false);

      // Preselect counter if specified and eligible, else pick first eligible
      if (initialCounterId && eligibleCounters.some((c) => c.id === Number(initialCounterId))) {
        setSelectedCounterId(String(initialCounterId));
      } else if (eligibleCounters.length > 0) {
        setSelectedCounterId(String(eligibleCounters[0].id));
      } else {
        setSelectedCounterId('');
      }

      setTimeout(() => {
        nameInputRef.current?.focus();
      }, 50);
    }
  }, [isOpen, canteenId, initialCounterId, eligibleCounters]);

  if (!isOpen) return null;

  // Selected counter object
  const activeCounterObj = counters.find((c) => c.id === Number(selectedCounterId));

  const validate = () => {
    const errs = {};

    if (!selectedCounterId) {
      errs.counterId = 'Please select a counter.';
    } else if (!eligibleCounters.some((c) => c.id === Number(selectedCounterId))) {
      errs.counterId = 'Selected counter is not eligible for a new service session.';
    }

    const trimmed = sessionName.trim();
    if (!trimmed) {
      errs.sessionName = 'Session name is required.';
    } else if (trimmed.length > 100) {
      errs.sessionName = 'Session name must not exceed 100 characters.';
    }

    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();

    // Guard against canteen context shift during modal usage
    if (boundCanteenIdRef.current !== canteenId) {
      setSubmitError('Canteen context changed while form was open. Please reopen modal.');
      return;
    }

    if (!validate()) return;

    setIsSubmitting(true);
    setSubmitError(null);

    try {
      const created = await sessionService.createServiceSession(
        canteenId,
        Number(selectedCounterId),
        { session_name: sessionName.trim() },
        { token }
      );

      if (onSuccess) {
        onSuccess(created);
      }
      onClose();
    } catch (err) {
      console.error('[StartSessionModal] Error creating session:', err);
      if (err.status === 409) {
        setSubmitError(
          err.message || 'An active service session already exists for this counter.'
        );
      } else if (err.status === 403) {
        setSubmitError('Permission denied: Manager authority required for this counter.');
      } else if (err.status === 400) {
        setSubmitError(err.message || 'Cannot start session: Counter is inactive or invalid.');
      } else {
        setSubmitError(err.message || 'Failed to start service session. Please try again.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <ModalShell size="standard" onClose={onClose} disableDismiss={isSubmitting} ariaLabelledBy="start-session-modal-title">
        {/* Header */}
        <div className="modal-header flex items-center justify-between">
          <div>
            <h2
              id="start-session-modal-title"
              className="text-xl font-bold text-slate-900 dark:text-white"
            >
              Start Session
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
              {selectedCanteen?.name || `Canteen ${canteenId}`}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isSubmitting}
            className="sqms-icon-button"
            aria-label="Close modal"
          >
            <AppIcon name="close" size={16} />
          </button>
        </div>

        {/* Global Error Alert */}
        {submitError && (
          <div
            className="p-3 my-4 text-sm text-red-700 bg-red-50 dark:bg-red-950/40 dark:text-red-300 rounded-xl border border-red-200 dark:border-red-900"
            role="alert"
          >
            {submitError}
          </div>
        )}

        {/* Form */}
        <form onSubmit={handleSubmit} className="modal-body">
          {/* Counter Selector */}
          <div>
            <label
              htmlFor="session-counter-select"
              className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1"
            >
              Counter <span className="text-red-500">*</span>
            </label>
            {eligibleCounters.length === 0 ? (
              <div className="p-3 text-sm text-amber-700 bg-amber-50 dark:bg-amber-950/30 dark:text-amber-300 rounded-lg border border-amber-200 dark:border-amber-900">
                No eligible counters available to start a session. All counters are either inactive, already have an active session, or require manager authority.
              </div>
            ) : (
              <select
                id="session-counter-select"
                value={selectedCounterId}
                onChange={(e) => setSelectedCounterId(e.target.value)}
                disabled={isSubmitting}
                className={`w-full px-3 py-2 text-sm bg-white dark:bg-slate-800 border rounded-xl focus:ring-2 focus:ring-primary-500 focus:outline-none transition-colors ${
                  errors.counterId
                    ? 'border-red-500 focus:border-red-500'
                    : 'border-slate-300 dark:border-slate-700'
                }`}
              >
                {eligibleCounters.map((ctr) => (
                  <option key={ctr.id} value={ctr.id}>
                    Counter {ctr.counter_number} — {displayCounterName(ctr)}
                  </option>
                ))}
              </select>
            )}
            {errors.counterId && (
              <p className="mt-1 text-xs text-red-500">{errors.counterId}</p>
            )}
          </div>

          {/* Session Name */}
          <div>
            <label
              htmlFor="session-name-input"
              className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1"
            >
              Session Name <span className="text-red-500">*</span>
            </label>
            <input
              id="session-name-input"
              ref={nameInputRef}
              type="text"
              value={sessionName}
              onChange={(e) => setSessionName(e.target.value)}
              placeholder="e.g., Lunch, Evening or Dinner"
              maxLength={100}
              disabled={isSubmitting || eligibleCounters.length === 0}
              className={`w-full px-3 py-2 text-sm bg-white dark:bg-slate-800 border rounded-xl focus:ring-2 focus:ring-primary-500 focus:outline-none transition-colors ${
                errors.sessionName
                  ? 'border-red-500 focus:border-red-500'
                  : 'border-slate-300 dark:border-slate-700'
              }`}
            />
            {errors.sessionName && (
              <p className="mt-1 text-xs text-red-500">{errors.sessionName}</p>
            )}
            <p className="mt-1 text-xs text-slate-400">
              Use 1–100 characters.
            </p>
          </div>

          {/* Initial Token Invariant Notice */}
          <div className="p-3 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700 text-xs text-slate-600 dark:text-slate-300 space-y-1">
            <p className="font-semibold text-slate-700 dark:text-slate-200">Token Sequence</p>
            <p>New orders start at token 1. Serving starts at 0.</p>
          </div>

          {/* Action Buttons */}
          <div className="modal-actions flex items-center justify-end gap-3">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="btn btn-outline btn-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting || eligibleCounters.length === 0}
              className="btn btn-primary btn-sm"
            >
              {isSubmitting ? (
                <>
                  <span className="inline-block w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                  Starting Session...
                </>
              ) : (
                'Start Session'
              )}
            </button>
          </div>
        </form>
    </ModalShell>
  );
}
