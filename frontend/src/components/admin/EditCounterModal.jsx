/**
 * EditCounterModal Component.
 *
 * Implements Stage 9.10.3 Task 7 (Counter Editing) & Task 8 (Deactivation Safety):
 * - Modal dialog for editing an existing counter's name, sequence number, and active status.
 * - Bound to immutable canteen_id and counter_id to prevent cross-canteen mutation leaks.
 * - Strict client-side validation aligning with backend Pydantic CounterUpdate schema.
 * - Comprehensive deactivation safety notice & confirmation explaining verified operational impacts:
 *   1. Customer discovery and new ordering prevented.
 *   2. Active sessions remain open and operational.
 *   3. Existing unfulfilled orders remain fulfillable and tokens can still be served.
 *   4. Historical records and menu item links preserved.
 *   5. Full reactivation available at any time.
 * - Error handling for HTTP 409 (sequence conflict) and HTTP 403 (unauthorized role).
 */

import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { canteenService } from '../../services/canteenService.js';

export default function EditCounterModal({ isOpen, onClose, counter, canteenId, onSuccess }) {
  const { token } = useAuth();

  const [formData, setFormData] = useState({
    name: '',
    counter_number: '',
    is_active: true,
  });
  const [formErrors, setFormErrors] = useState({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [showDeactivateConfirm, setShowDeactivateConfirm] = useState(false);

  const nameInputRef = useRef(null);

  // Sync form data when modal opens with target counter
  useEffect(() => {
    if (isOpen && counter) {
      setFormData({
        name: counter.name || '',
        counter_number: counter.counter_number !== undefined ? String(counter.counter_number) : '',
        is_active: Boolean(counter.is_active),
      });
      setFormErrors({});
      setSubmitError(null);
      setIsSubmitting(false);
      setShowDeactivateConfirm(false);

      setTimeout(() => {
        nameInputRef.current?.focus();
      }, 50);
    }
  }, [isOpen, counter]);

  // Close on Escape key press
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && isOpen && !isSubmitting) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, isSubmitting, onClose]);

  if (!isOpen || !counter) return null;

  const validateForm = () => {
    const errors = {};
    const trimmedName = formData.name.trim();

    if (!trimmedName) {
      errors.name = 'Counter name is required.';
    } else if (trimmedName.length > 100) {
      errors.name = 'Counter name cannot exceed 100 characters.';
    }

    const num = parseInt(formData.counter_number, 10);
    if (!formData.counter_number || isNaN(num) || num < 1) {
      errors.counter_number = 'Counter sequence number must be a positive integer (>= 1).';
    }

    setFormErrors(errors);
    return Object.keys(errors).length === 0;
  };

  const handleChange = (e) => {
    const { name, value, type, checked } = e.target;
    const newVal = type === 'checkbox' ? checked : value;

    setFormData((prev) => ({
      ...prev,
      [name]: newVal,
    }));

    if (formErrors[name]) {
      setFormErrors((prev) => ({ ...prev, [name]: null }));
    }
    setSubmitError(null);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!validateForm()) return;

    // If counter is currently active and user is deactivating it, intercept with confirmation
    if (counter.is_active && !formData.is_active && !showDeactivateConfirm) {
      setShowDeactivateConfirm(true);
      return;
    }

    executeSubmission();
  };

  const executeSubmission = async () => {
    setIsSubmitting(true);
    setSubmitError(null);

    try {
      const payload = {
        name: formData.name.trim(),
        counter_number: parseInt(formData.counter_number, 10),
        is_active: Boolean(formData.is_active),
      };

      const updated = await canteenService.updateCounter(canteenId, counter.id, payload, { token });
      if (onSuccess) {
        onSuccess(updated);
      }
      onClose();
    } catch (err) {
      console.error('[EditCounterModal] Update failed:', err);
      if (err.status === 409) {
        setSubmitError(
          `A counter with sequence number #${formData.counter_number} already exists in this canteen. Counter numbers must be unique per canteen.`
        );
      } else if (err.status === 403) {
        setSubmitError(
          'Permission denied: Active MANAGER role required to edit this counter.'
        );
      } else if (err.status === 404) {
        setSubmitError('Counter not found in this canteen.');
      } else if (err.data && typeof err.data === 'object' && err.data.detail) {
        if (typeof err.data.detail === 'string') {
          setSubmitError(err.data.detail);
        } else if (Array.isArray(err.data.detail)) {
          setSubmitError(err.data.detail.map((d) => d.msg || JSON.stringify(d)).join(', '));
        } else {
          setSubmitError(JSON.stringify(err.data.detail));
        }
      } else {
        setSubmitError(err.message || 'Failed to update counter.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      className="modal-backdrop fixed inset-0 bg-black/60 flex items-center justify-center p-4 z-50"
      onClick={(e) => {
        if (e.target === e.currentTarget && !isSubmitting) {
          onClose();
        }
      }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="edit-counter-title"
    >
      <div className="modal-card bg-surface border rounded-xl max-w-md w-full p-6 shadow-2xl">
        <div className="modal-header flex items-center justify-between pb-3 border-b mb-4">
          <div className="flex items-center gap-2">
            <span className="text-xl">✏️</span>
            <div>
              <h3 id="edit-counter-title" className="text-lg font-bold leading-tight">
                Edit Counter #{counter.counter_number}
              </h3>
              <span className="text-xs text-muted">ID: #{counter.id}</span>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="btn btn-subtle btn-xs text-muted"
            disabled={isSubmitting}
            aria-label="Close modal"
          >
            ✕
          </button>
        </div>

        {submitError && (
          <div className="error-banner mb-4">
            <div className="error-title">Update Failed</div>
            <div className="error-message text-xs">{submitError}</div>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="form-group">
            <label className="form-label text-sm font-semibold block mb-1" htmlFor="edit-counter-name">
              Counter Display Name <span className="text-danger">*</span>
            </label>
            <input
              id="edit-counter-name"
              ref={nameInputRef}
              name="name"
              type="text"
              className={`form-input w-full ${formErrors.name ? 'input-error' : ''}`}
              placeholder="e.g. Counter 1 - Hot Meals"
              value={formData.name}
              onChange={handleChange}
              maxLength={100}
              disabled={isSubmitting}
              required
            />
            {formErrors.name && (
              <span className="form-error-msg text-xs text-danger mt-1 block">
                {formErrors.name}
              </span>
            )}
            <span className="text-xs text-muted block mt-1">
              Descriptive label shown to customers and kitchen operators (max 100 characters).
            </span>
          </div>

          <div className="form-group">
            <label className="form-label text-sm font-semibold block mb-1" htmlFor="edit-counter-number">
              Sequence Number <span className="text-danger">*</span>
            </label>
            <input
              id="edit-counter-number"
              name="counter_number"
              type="number"
              min="1"
              step="1"
              className={`form-input w-full ${formErrors.counter_number ? 'input-error' : ''}`}
              placeholder="e.g. 1"
              value={formData.counter_number}
              onChange={handleChange}
              disabled={isSubmitting}
              required
            />
            {formErrors.counter_number && (
              <span className="form-error-msg text-xs text-danger mt-1 block">
                {formErrors.counter_number}
              </span>
            )}
            <span className="text-xs text-muted block mt-1">
              Unique positive integer sequence number within this canteen.
            </span>
          </div>

          {/* Active Status Toggle */}
          <div className="form-group-checkbox border-t pt-3">
            <label className="checkbox-label flex items-start gap-3 cursor-pointer">
              <input
                type="checkbox"
                name="is_active"
                checked={formData.is_active}
                onChange={handleChange}
                disabled={isSubmitting}
                className="checkbox-input mt-1"
              />
              <div>
                <span className="font-semibold text-sm block">Counter Active Status</span>
                <span className="text-xs text-muted block">
                  {formData.is_active
                    ? 'Active: Staff can start sessions and customers can place orders for this counter.'
                    : 'Deactivated: New customer orders blocked; existing active sessions & orders continue.'}
                </span>
              </div>
            </label>
          </div>

          {/* Deactivation Safety Notice & Confirmation */}
          {showDeactivateConfirm && (
            <div className="alert alert-warning text-xs p-3 rounded-lg border border-warning/40 bg-warning/10 space-y-2 mt-3 animate-fade-in">
              <div className="flex items-center gap-1 font-bold text-warning-dark">
                <span>⚠️</span>
                <span>Confirm Counter Deactivation</span>
              </div>
              <p>
                Deactivating <strong>{counter.name}</strong> has the following verified operational effects:
              </p>
              <ul className="list-disc pl-4 space-y-1 text-muted">
                <li>Customers will not be able to discover this counter or place new orders for its items.</li>
                <li><strong>No data loss:</strong> Counter records, menu items, and order history are strictly preserved.</li>
                <li><strong>Active sessions stay open:</strong> Any running session continues until staff manually close it.</li>
                <li><strong>Orders fulfillable:</strong> Kitchen staff can continue serving tokens and advancing order statuses.</li>
                <li>The counter can be reactivated at any time by toggling this setting back on.</li>
              </ul>
              <div className="flex justify-end gap-2 pt-2 border-t border-warning/20">
                <button
                  type="button"
                  onClick={() => {
                    setShowDeactivateConfirm(false);
                    setFormData((prev) => ({ ...prev, is_active: true }));
                  }}
                  className="btn btn-subtle btn-xs"
                  disabled={isSubmitting}
                >
                  Keep Active
                </button>
                <button
                  type="button"
                  onClick={executeSubmission}
                  className="btn btn-danger btn-xs"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? 'Deactivating...' : 'Confirm Deactivation'}
                </button>
              </div>
            </div>
          )}

          <div className="modal-actions flex justify-end gap-3 pt-3 border-t">
            <button
              type="button"
              onClick={onClose}
              className="btn btn-secondary btn-sm"
              disabled={isSubmitting}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary btn-sm flex items-center gap-1"
              disabled={isSubmitting}
            >
              {isSubmitting ? (
                <>
                  <span className="animate-spin text-xs">⏳</span> Saving...
                </>
              ) : (
                'Save Changes'
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
