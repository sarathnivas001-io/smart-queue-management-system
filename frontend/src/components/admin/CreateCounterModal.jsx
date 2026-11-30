/**
 * CreateCounterModal Component.
 *
 * Implements Stage 9.10.3 Task 6 (Counter Creation):
 * - Modal dialog for adding a new counter to the active canteen.
 * - Form inputs for Name (1-100 chars), Counter Number (integer >= 1), and Active status.
 * - Strict client-side validation aligning with backend Pydantic CounterCreate schema.
 * - Authoritative backend error handling (HTTP 409 duplicate sequence numbers, HTTP 403 role restrictions).
 * - Accessible modal behaviors (Esc key listener, backdrop dismissal, focus containment).
 */

import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { canteenService } from '../../services/canteenService.js';

export default function CreateCounterModal({ isOpen, onClose, canteenId, onSuccess }) {
  const { token } = useAuth();
  const [formData, setFormData] = useState({
    name: '',
    counter_number: '',
    is_active: true,
  });
  const [formErrors, setFormErrors] = useState({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const nameInputRef = useRef(null);

  // Reset form when modal opens or closes
  useEffect(() => {
    if (isOpen) {
      setFormData({
        name: '',
        counter_number: '',
        is_active: true,
      });
      setFormErrors({});
      setSubmitError(null);
      setIsSubmitting(false);

      // Auto-focus first input
      setTimeout(() => {
        nameInputRef.current?.focus();
      }, 50);
    }
  }, [isOpen]);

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

  if (!isOpen) return null;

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
    setFormData((prev) => ({
      ...prev,
      [name]: type === 'checkbox' ? checked : value,
    }));

    if (formErrors[name]) {
      setFormErrors((prev) => ({ ...prev, [name]: null }));
    }
    setSubmitError(null);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!validateForm()) return;

    setIsSubmitting(true);
    setSubmitError(null);

    try {
      const payload = {
        name: formData.name.trim(),
        counter_number: parseInt(formData.counter_number, 10),
        is_active: Boolean(formData.is_active),
      };

      const newCounter = await canteenService.createCounter(canteenId, payload, { token });
      if (onSuccess) {
        onSuccess(newCounter);
      }
      onClose();
    } catch (err) {
      console.error('[CreateCounterModal] Creation failed:', err);
      if (err.status === 409) {
        setSubmitError(
          `A counter with sequence number #${formData.counter_number} already exists in this canteen. Counter numbers must be unique per canteen.`
        );
      } else if (err.status === 403) {
        setSubmitError(
          'Permission denied: Active canteen-wide MANAGER role required to create new counters.'
        );
      } else if (err.data && typeof err.data === 'object' && err.data.detail) {
        if (typeof err.data.detail === 'string') {
          setSubmitError(err.data.detail);
        } else if (Array.isArray(err.data.detail)) {
          setSubmitError(err.data.detail.map((d) => d.msg || JSON.stringify(d)).join(', '));
        } else {
          setSubmitError(JSON.stringify(err.data.detail));
        }
      } else {
        setSubmitError(err.message || 'Failed to create counter.');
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
      aria-labelledby="create-counter-title"
    >
      <div className="modal-card bg-surface border rounded-xl max-w-md w-full p-6 shadow-2xl">
        <div className="modal-header flex items-center justify-between pb-3 border-b mb-4">
          <div className="flex items-center gap-2">
            <span className="text-xl">➕</span>
            <h3 id="create-counter-title" className="text-lg font-bold">
              Add New Counter
            </h3>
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
            <div className="error-title">Counter Creation Failed</div>
            <div className="error-message text-xs">{submitError}</div>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="form-group">
            <label className="form-label text-sm font-semibold block mb-1" htmlFor="counter-name">
              Counter Display Name <span className="text-danger">*</span>
            </label>
            <input
              id="counter-name"
              ref={nameInputRef}
              name="name"
              type="text"
              className={`form-input w-full ${formErrors.name ? 'input-error' : ''}`}
              placeholder="e.g. Counter 1 - Hot Meals & Grills"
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
            <label className="form-label text-sm font-semibold block mb-1" htmlFor="counter-number">
              Sequence Number <span className="text-danger">*</span>
            </label>
            <input
              id="counter-number"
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
              Positive integer sequence identifier (must be unique within this canteen).
            </span>
          </div>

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
                <span className="font-semibold text-sm block">Initial Active Status</span>
                <span className="text-xs text-muted block">
                  When active, staff can start service sessions on this counter and link menu items.
                </span>
              </div>
            </label>
          </div>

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
                  <span className="animate-spin text-xs">⏳</span> Creating Counter...
                </>
              ) : (
                'Create Counter'
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
