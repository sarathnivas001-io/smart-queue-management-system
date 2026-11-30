/**
 * CreateCategoryModal Component.
 *
 * Implements Stage 9.10.5 Task 10:
 * - Creates a new category under POST /api/v1/canteens/:canteenId/categories.
 * - Form inputs: Name (required, 1-100), Display Order (ge 0, default 0), Initial is_active (default true).
 * - Field-level validation, duplicate submission protection, and conflict error handling (HTTP 409).
 * - Focus management, keyboard accessibility (Escape to close), and input preservation on error.
 */

import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { menuService } from '../../services/menuService.js';

export default function CreateCategoryModal({ isOpen, onClose, onSuccess, canteenId }) {
  const { token } = useAuth();

  // Form Fields
  const [name, setName] = useState('');
  const [displayOrder, setDisplayOrder] = useState('0');
  const [isActive, setIsActive] = useState(true);

  // Status & Validation
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);

  const nameInputRef = useRef(null);
  const boundCanteenIdRef = useRef(canteenId);

  // Reset or initialize state on modal open
  useEffect(() => {
    if (isOpen) {
      setName('');
      setDisplayOrder('0');
      setIsActive(true);
      setErrors({});
      setSubmitError(null);
      setIsSubmitting(false);
      boundCanteenIdRef.current = canteenId;

      setTimeout(() => {
        nameInputRef.current?.focus();
      }, 50);
    }
  }, [isOpen, canteenId]);

  // Escape key handler
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && !isSubmitting) {
        onClose();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, isSubmitting, onClose]);

  if (!isOpen) return null;

  const validate = () => {
    const errs = {};
    const trimmed = name.trim();

    if (!trimmed) {
      errs.name = 'Category name is required.';
    } else if (trimmed.length > 100) {
      errs.name = 'Category name must not exceed 100 characters.';
    }

    const orderNum = Number(displayOrder);
    if (displayOrder === '' || isNaN(orderNum) || !Number.isInteger(orderNum) || orderNum < 0) {
      errs.displayOrder = 'Display order must be an integer greater than or equal to 0.';
    }

    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError(null);

    // Stale modal guard
    if (boundCanteenIdRef.current !== canteenId) {
      setSubmitError('Canteen selection changed while editing. Please reopen the modal.');
      return;
    }

    if (!validate()) return;

    setIsSubmitting(true);
    try {
      const payload = {
        name: name.trim(),
        display_order: parseInt(displayOrder, 10),
        is_active: Boolean(isActive),
      };

      const created = await menuService.createCategory(canteenId, payload, { token });
      onSuccess?.(created, `Category "${created.name}" created successfully.`);
      onClose();
    } catch (err) {
      console.error('[CreateCategoryModal] Failed to create category:', err);
      if (err.status === 409) {
        setSubmitError(err.message || `A category named "${name.trim()}" already exists in this canteen.`);
      } else if (err.status === 403) {
        setSubmitError('Permission denied: Canteen-wide Manager privileges are required to create categories.');
      } else if (err.status === 400 || err.status === 422) {
        setSubmitError(err.message || 'Validation failed. Please review your input.');
      } else {
        setSubmitError(err.message || 'An unexpected error occurred while creating the category.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={(e) => e.target === e.currentTarget && !isSubmitting && onClose()}>
      <div
        className="modal-container max-w-md w-full animate-scale-up"
        role="dialog"
        aria-modal="true"
        aria-labelledby="create-category-title"
      >
        <div className="modal-header">
          <div className="flex items-center gap-2">
            <span className="text-xl">📁</span>
            <h3 id="create-category-title" className="modal-title font-bold text-lg">
              Add Menu Category
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="btn btn-ghost btn-sm btn-circle"
            disabled={isSubmitting}
            aria-label="Close modal"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit} className="modal-body space-y-4">
          {submitError && (
            <div className="alert alert-error text-xs p-3 rounded-lg border border-red-500/40 bg-red-500/10">
              <span className="font-semibold">Error:</span> {submitError}
            </div>
          )}

          {/* Category Name */}
          <div className="form-group">
            <label htmlFor="category-name-input" className="form-label font-medium text-sm">
              Category Name <span className="text-red-500">*</span>
            </label>
            <input
              id="category-name-input"
              ref={nameInputRef}
              type="text"
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                if (errors.name) setErrors((prev) => ({ ...prev, name: null }));
              }}
              placeholder="e.g. Hot Meals, Beverages, Snacks"
              className={`input input-bordered w-full ${errors.name ? 'input-error' : ''}`}
              maxLength={100}
              disabled={isSubmitting}
              required
            />
            {errors.name ? (
              <span className="text-error text-xs mt-1 block">{errors.name}</span>
            ) : (
              <span className="text-xs text-muted mt-1 block">Maximum 100 characters. Unique within this canteen.</span>
            )}
          </div>

          {/* Display Order */}
          <div className="form-group">
            <label htmlFor="category-order-input" className="form-label font-medium text-sm">
              Display Order
            </label>
            <input
              id="category-order-input"
              type="number"
              min="0"
              step="1"
              value={displayOrder}
              onChange={(e) => {
                setDisplayOrder(e.target.value);
                if (errors.displayOrder) setErrors((prev) => ({ ...prev, displayOrder: null }));
              }}
              className={`input input-bordered w-full ${errors.displayOrder ? 'input-error' : ''}`}
              disabled={isSubmitting}
            />
            {errors.displayOrder ? (
              <span className="text-error text-xs mt-1 block">{errors.displayOrder}</span>
            ) : (
              <span className="text-xs text-muted mt-1 block">
                Lower numbers appear first on customer menus. Multiple categories can share the same order.
              </span>
            )}
          </div>

          {/* Initial Active Status */}
          <div className="form-group pt-1">
            <label className="label cursor-pointer justify-start gap-3 p-0">
              <input
                type="checkbox"
                checked={isActive}
                onChange={(e) => setIsActive(e.target.checked)}
                className="checkbox checkbox-primary"
                disabled={isSubmitting}
              />
              <div>
                <span className="label-text font-medium text-sm">Active category</span>
                <span className="text-xs text-muted block">
                  Active categories and their available items are immediately discoverable to customers.
                </span>
              </div>
            </label>
          </div>

          <div className="modal-actions flex justify-end gap-2 pt-3 border-t border-base-200">
            <button
              type="button"
              onClick={onClose}
              className="btn btn-outline btn-sm"
              disabled={isSubmitting}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={isSubmitting}
            >
              {isSubmitting ? (
                <>
                  <span className="loading loading-spinner loading-xs mr-1"></span>
                  Creating...
                </>
              ) : (
                'Create Category'
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
