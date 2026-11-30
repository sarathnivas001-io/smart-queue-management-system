/**
 * EditCategoryModal Component.
 *
 * Implements Stage 9.10.5 Task 11 (Edit Category) & Task 13 (Deactivation Safety):
 * - Updates category via PATCH /api/v1/canteens/:canteenId/categories/:categoryId.
 * - Form inputs: Name (required, 1-100), Display Order (ge 0), is_active (boolean).
 * - Prefills existing values, keeps Category ID and Canteen ID immutable.
 * - Deactivation Safety Dialog: Explains verified operational consequences before deactivating.
 * - Field-level validation, duplicate submission protection, and conflict error handling (HTTP 409).
 */

import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { menuService } from '../../services/menuService.js';

export default function EditCategoryModal({ isOpen, category, onClose, onSuccess, canteenId }) {
  const { token } = useAuth();

  // Form Fields
  const [name, setName] = useState('');
  const [displayOrder, setDisplayOrder] = useState('0');
  const [isActive, setIsActive] = useState(true);

  // Deactivation confirmation state
  const [showDeactivateConfirm, setShowDeactivateConfirm] = useState(false);

  // Status & Validation
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);

  const nameInputRef = useRef(null);
  const boundCanteenIdRef = useRef(canteenId);
  const boundCategoryIdRef = useRef(category?.id);

  // Prefill on open or category change
  useEffect(() => {
    if (isOpen && category) {
      setName(category.name || '');
      setDisplayOrder(String(category.display_order ?? 0));
      setIsActive(Boolean(category.is_active));
      setShowDeactivateConfirm(false);
      setErrors({});
      setSubmitError(null);
      setIsSubmitting(false);
      boundCanteenIdRef.current = canteenId;
      boundCategoryIdRef.current = category.id;

      setTimeout(() => {
        nameInputRef.current?.focus();
      }, 50);
    }
  }, [isOpen, category, canteenId]);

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

  if (!isOpen || !category) return null;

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

  const executeSubmission = async () => {
    setIsSubmitting(true);
    setSubmitError(null);

    try {
      const payload = {
        name: name.trim(),
        display_order: parseInt(displayOrder, 10),
        is_active: Boolean(isActive),
      };

      const updated = await menuService.updateCategory(canteenId, category.id, payload, { token });
      onSuccess?.(updated, `Category "${updated.name}" updated successfully.`);
      onClose();
    } catch (err) {
      console.error('[EditCategoryModal] Failed to update category:', err);
      if (err.status === 409) {
        setSubmitError(err.message || `A category named "${name.trim()}" already exists in this canteen.`);
      } else if (err.status === 403) {
        setSubmitError('Permission denied: Canteen-wide Manager privileges are required to edit categories.');
      } else if (err.status === 404) {
        setSubmitError('Category not found or does not belong to this canteen.');
      } else if (err.status === 400 || err.status === 422) {
        setSubmitError(err.message || 'Validation failed. Please review your input.');
      } else {
        setSubmitError(err.message || 'An unexpected error occurred while updating the category.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    setSubmitError(null);

    // Stale modal guard
    if (boundCanteenIdRef.current !== canteenId || boundCategoryIdRef.current !== category.id) {
      setSubmitError('Context selection changed while editing. Please reopen the modal.');
      return;
    }

    if (!validate()) return;

    // Check if category is being deactivated from an active state
    if (category.is_active && !isActive && !showDeactivateConfirm) {
      setShowDeactivateConfirm(true);
      return;
    }

    executeSubmission();
  };

  return (
    <div className="modal-backdrop" onClick={(e) => e.target === e.currentTarget && !isSubmitting && onClose()}>
      <div
        className="modal-container max-w-md w-full animate-scale-up"
        role="dialog"
        aria-modal="true"
        aria-labelledby="edit-category-title"
      >
        <div className="modal-header">
          <div className="flex items-center gap-2">
            <span className="text-xl">✏️</span>
            <div>
              <h3 id="edit-category-title" className="modal-title font-bold text-lg">
                Edit Category
              </h3>
              <span className="text-xs text-muted">Category ID #{category.id}</span>
            </div>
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
            <label htmlFor="edit-category-name-input" className="form-label font-medium text-sm">
              Category Name <span className="text-red-500">*</span>
            </label>
            <input
              id="edit-category-name-input"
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
            <label htmlFor="edit-category-order-input" className="form-label font-medium text-sm">
              Display Order
            </label>
            <input
              id="edit-category-order-input"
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
                Lower numbers appear first on customer menus.
              </span>
            )}
          </div>

          {/* Active Status */}
          <div className="form-group pt-1">
            <label className="label cursor-pointer justify-start gap-3 p-0">
              <input
                type="checkbox"
                checked={isActive}
                onChange={(e) => {
                  setIsActive(e.target.checked);
                  if (e.target.checked) setShowDeactivateConfirm(false);
                }}
                className="checkbox checkbox-primary"
                disabled={isSubmitting}
              />
              <div>
                <span className="label-text font-medium text-sm">Active category</span>
                <span className="text-xs text-muted block">
                  {isActive
                    ? 'Active: Category and its available items are visible to customers.'
                    : 'Deactivated: Hidden from customers; items cannot be newly ordered.'}
                </span>
              </div>
            </label>
          </div>

          {/* Deactivation Safety Notice & Confirmation */}
          {showDeactivateConfirm && (
            <div className="alert alert-warning text-xs p-3 rounded-lg border border-warning/40 bg-warning/10 space-y-2 animate-fade-in">
              <div className="flex items-center gap-1 font-bold text-warning-dark">
                <span>⚠️</span>
                <span>Confirm Category Deactivation</span>
              </div>
              <p>
                Deactivating category <strong>"{category.name}"</strong> has the following verified effects:
              </p>
              <ul className="list-disc pl-4 space-y-1 text-muted">
                <li>This category will immediately disappear from customer menu browsing.</li>
                <li>Associated menu items will be hidden from customer browse and cannot be newly ordered.</li>
                <li><strong>Existing orders unaffected:</strong> Pre-existing orders containing items from this category remain valid and fulfilled normally.</li>
                <li><strong>No items deleted:</strong> Individual menu items and their availability configurations remain intact.</li>
                <li><strong>Reversible:</strong> You can reactivate this category at any time to restore customer visibility.</li>
              </ul>
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    setShowDeactivateConfirm(false);
                    setIsActive(true);
                  }}
                  className="btn btn-subtle btn-xs"
                  disabled={isSubmitting}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={executeSubmission}
                  className="btn btn-warning btn-xs"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? 'Deactivating...' : 'Confirm Deactivation'}
                </button>
              </div>
            </div>
          )}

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
                  Saving...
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
