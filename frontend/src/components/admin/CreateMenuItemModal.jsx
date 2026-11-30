/**
 * CreateMenuItemModal Component.
 *
 * Implements Stage 9.10.5 Task 15 (Create Item), Task 16 (Decimal Pricing), and Task 19 (Image Preview):
 * - Creates a new food item via POST /api/v1/canteens/:canteenId/items.
 * - Form inputs: Name (1-150), Description (max 1000), Category ID, Counter ID,
 *   Price (Decimal string, 2 decimal places, non-negative), Prep Time (ge 0), Image URL (max 500), is_available.
 * - Least-privilege counter scoping: Only offers counters the user has authority to manage (canManageCounter).
 * - Decimal pricing integrity: Preserves inputs as decimal strings, validates format before submission.
 * - Safe image preview with empty/error fallback (rejects javascript: and unsafe schemes).
 * - Field-level validation, duplicate submission protection, and conflict error handling (HTTP 409).
 */

import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';
import { menuService } from '../../services/menuService.js';

export default function CreateMenuItemModal({
  isOpen,
  onClose,
  onSuccess,
  canteenId,
  categories = [],
  counters = [],
}) {
  const { token } = useAuth();
  const { canManageCounter } = useAdmin();

  // Form Fields
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [counterId, setCounterId] = useState('');
  const [price, setPrice] = useState('');
  const [prepTime, setPrepTime] = useState('');
  const [imageUrl, setImageUrl] = useState('');
  const [isAvailable, setIsAvailable] = useState(true);

  // Status & Validation
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);
  const [imageLoadError, setImageLoadError] = useState(false);

  const nameInputRef = useRef(null);
  const boundCanteenIdRef = useRef(canteenId);

  // Filter counters to only those the administrator is authorized to manage
  const manageableCounters = counters.filter((c) => canManageCounter(c.id));

  // Reset or initialize state on modal open
  useEffect(() => {
    if (isOpen) {
      setName('');
      setDescription('');
      // Default to first active category if available
      const defaultCat = categories.find((c) => c.is_active) || categories[0];
      setCategoryId(defaultCat ? String(defaultCat.id) : '');
      // Default to first manageable counter
      const defaultCtr = manageableCounters[0];
      setCounterId(defaultCtr ? String(defaultCtr.id) : '');
      setPrice('');
      setPrepTime('');
      setImageUrl('');
      setIsAvailable(true);
      setErrors({});
      setSubmitError(null);
      setImageLoadError(false);
      setIsSubmitting(false);
      boundCanteenIdRef.current = canteenId;

      setTimeout(() => {
        nameInputRef.current?.focus();
      }, 50);
    }
  }, [isOpen, canteenId, categories, counters]);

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

  // Safe image URL check
  const isSafeImageUrl = (url) => {
    if (!url) return true;
    const trimmed = url.trim().toLowerCase();
    return trimmed.startsWith('http://') || trimmed.startsWith('https://');
  };

  const validate = () => {
    const errs = {};
    const trimmedName = name.trim();

    // 1. Name validation
    if (!trimmedName) {
      errs.name = 'Item name is required.';
    } else if (trimmedName.length > 150) {
      errs.name = 'Item name must not exceed 150 characters.';
    }

    // 2. Category validation
    if (!categoryId) {
      errs.categoryId = 'Please select a menu category.';
    }

    // 3. Counter validation
    if (!counterId) {
      errs.counterId = 'Please select a fulfillment counter.';
    } else if (!canManageCounter(counterId)) {
      errs.counterId = 'You do not have management authority for this counter.';
    }

    // 4. Price validation (Decimal string, >= 0.00, max 2 decimal places)
    const trimmedPrice = price.trim();
    if (!trimmedPrice) {
      errs.price = 'Price is required.';
    } else {
      // Regex for valid non-negative decimal: e.g. 10, 10.5, 10.50
      const priceRegex = /^\d+(\.\d{1,2})?$/;
      if (!priceRegex.test(trimmedPrice)) {
        errs.price = 'Price must be a valid non-negative amount with at most 2 decimal places (e.g. 45.00).';
      } else {
        const numPrice = Number(trimmedPrice);
        if (isNaN(numPrice) || numPrice < 0) {
          errs.price = 'Price cannot be negative.';
        } else if (numPrice > 9999999.99) {
          errs.price = 'Price exceeds maximum allowed value.';
        }
      }
    }

    // 5. Preparation time validation (optional, integer >= 0)
    if (prepTime !== '') {
      const numPrep = Number(prepTime);
      if (isNaN(numPrep) || !Number.isInteger(numPrep) || numPrep < 0) {
        errs.prepTime = 'Preparation time must be a non-negative integer in minutes.';
      }
    }

    // 6. Image URL validation
    if (imageUrl.trim()) {
      if (imageUrl.trim().length > 500) {
        errs.imageUrl = 'Image URL must not exceed 500 characters.';
      } else if (!isSafeImageUrl(imageUrl.trim())) {
        errs.imageUrl = 'Image URL must start with http:// or https:// (unsafe schemes rejected).';
      }
    }

    // 7. Description validation
    if (description && description.length > 1000) {
      errs.description = 'Description must not exceed 1000 characters.';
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
      // Format decimal price to 2 decimal places string
      const formattedPrice = Number(price.trim()).toFixed(2);

      const payload = {
        name: name.trim(),
        description: description.trim() ? description.trim() : null,
        category_id: parseInt(categoryId, 10),
        counter_id: parseInt(counterId, 10),
        price: formattedPrice,
        is_available: Boolean(isAvailable),
        preparation_time_minutes: prepTime !== '' ? parseInt(prepTime, 10) : null,
        image_url: imageUrl.trim() ? imageUrl.trim() : null,
      };

      const created = await menuService.createMenuItem(canteenId, payload, { token });
      onSuccess?.(created, `Menu item "${created.name}" created successfully.`);
      onClose();
    } catch (err) {
      console.error('[CreateMenuItemModal] Failed to create item:', err);
      if (err.status === 409) {
        setSubmitError(
          err.message || `A menu item with name "${name.trim()}" already exists for the selected counter.`
        );
      } else if (err.status === 403) {
        setSubmitError('Permission denied: You do not have manager authority over the selected counter.');
      } else if (err.status === 400 || err.status === 422) {
        setSubmitError(err.message || 'Validation failed. Please review your input.');
      } else {
        setSubmitError(err.message || 'An unexpected error occurred while creating the menu item.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={(e) => e.target === e.currentTarget && !isSubmitting && onClose()}>
      <div
        className="modal-container max-w-lg w-full animate-scale-up"
        role="dialog"
        aria-modal="true"
        aria-labelledby="create-item-title"
      >
        <div className="modal-header">
          <div className="flex items-center gap-2">
            <span className="text-xl">🍔</span>
            <h3 id="create-item-title" className="modal-title font-bold text-lg">
              Add Menu Item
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

        <form onSubmit={handleSubmit} className="modal-body space-y-4 max-h-[75vh] overflow-y-auto pr-1">
          {submitError && (
            <div className="alert alert-error text-xs p-3 rounded-lg border border-red-500/40 bg-red-500/10">
              <span className="font-semibold">Error:</span> {submitError}
            </div>
          )}

          {manageableCounters.length === 0 && (
            <div className="alert alert-warning text-xs p-3 rounded-lg border border-warning/40 bg-warning/10">
              <span>⚠️ You do not have manager authority over any counters in this canteen to create items.</span>
            </div>
          )}

          {/* Item Name */}
          <div className="form-group">
            <label htmlFor="item-name-input" className="form-label font-medium text-sm">
              Item Name <span className="text-red-500">*</span>
            </label>
            <input
              id="item-name-input"
              ref={nameInputRef}
              type="text"
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                if (errors.name) setErrors((prev) => ({ ...prev, name: null }));
              }}
              placeholder="e.g. Masala Dosa, Cold Coffee, Veg Combo"
              className={`input input-bordered w-full ${errors.name ? 'input-error' : ''}`}
              maxLength={150}
              disabled={isSubmitting}
              required
            />
            {errors.name ? (
              <span className="text-error text-xs mt-1 block">{errors.name}</span>
            ) : (
              <span className="text-xs text-muted mt-1 block">Maximum 150 characters. Unique per counter.</span>
            )}
          </div>

          {/* Category & Counter Selection (Grid) */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {/* Category */}
            <div className="form-group">
              <label htmlFor="item-category-select" className="form-label font-medium text-sm">
                Category <span className="text-red-500">*</span>
              </label>
              <select
                id="item-category-select"
                value={categoryId}
                onChange={(e) => {
                  setCategoryId(e.target.value);
                  if (errors.categoryId) setErrors((prev) => ({ ...prev, categoryId: null }));
                }}
                className={`select select-bordered w-full ${errors.categoryId ? 'select-error' : ''}`}
                disabled={isSubmitting}
                required
              >
                <option value="">-- Select Category --</option>
                {categories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name} {!cat.is_active ? '(Inactive)' : ''}
                  </option>
                ))}
              </select>
              {errors.categoryId && (
                <span className="text-error text-xs mt-1 block">{errors.categoryId}</span>
              )}
            </div>

            {/* Counter Scope */}
            <div className="form-group">
              <label htmlFor="item-counter-select" className="form-label font-medium text-sm">
                Fulfillment Counter <span className="text-red-500">*</span>
              </label>
              <select
                id="item-counter-select"
                value={counterId}
                onChange={(e) => {
                  setCounterId(e.target.value);
                  if (errors.counterId) setErrors((prev) => ({ ...prev, counterId: null }));
                }}
                className={`select select-bordered w-full ${errors.counterId ? 'select-error' : ''}`}
                disabled={isSubmitting || manageableCounters.length === 0}
                required
              >
                <option value="">-- Select Counter --</option>
                {manageableCounters.map((ctr) => (
                  <option key={ctr.id} value={ctr.id}>
                    Counter #{ctr.counter_number} — {ctr.name} {!ctr.is_active ? '(Inactive)' : ''}
                  </option>
                ))}
              </select>
              {errors.counterId && (
                <span className="text-error text-xs mt-1 block">{errors.counterId}</span>
              )}
            </div>
          </div>

          {/* Price & Prep Time (Grid) */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {/* Price (Decimal string preservation) */}
            <div className="form-group">
              <label htmlFor="item-price-input" className="form-label font-medium text-sm">
                Price (₹) <span className="text-red-500">*</span>
              </label>
              <div className="relative">
                <span className="absolute left-3 top-2 text-sm text-muted">₹</span>
                <input
                  id="item-price-input"
                  type="text"
                  inputMode="decimal"
                  value={price}
                  onChange={(e) => {
                    setPrice(e.target.value);
                    if (errors.price) setErrors((prev) => ({ ...prev, price: null }));
                  }}
                  placeholder="0.00"
                  className={`input input-bordered w-full pl-7 ${errors.price ? 'input-error' : ''}`}
                  disabled={isSubmitting}
                  required
                />
              </div>
              {errors.price ? (
                <span className="text-error text-xs mt-1 block">{errors.price}</span>
              ) : (
                <span className="text-xs text-muted mt-1 block">Authoritative Decimal monetary value (e.g. 45.00).</span>
              )}
            </div>

            {/* Preparation Time */}
            <div className="form-group">
              <label htmlFor="item-preptime-input" className="form-label font-medium text-sm">
                Preparation Time (Mins)
              </label>
              <input
                id="item-preptime-input"
                type="number"
                min="0"
                step="1"
                value={prepTime}
                onChange={(e) => {
                  setPrepTime(e.target.value);
                  if (errors.prepTime) setErrors((prev) => ({ ...prev, prepTime: null }));
                }}
                placeholder="e.g. 10"
                className={`input input-bordered w-full ${errors.prepTime ? 'input-error' : ''}`}
                disabled={isSubmitting}
              />
              {errors.prepTime ? (
                <span className="text-error text-xs mt-1 block">{errors.prepTime}</span>
              ) : (
                <span className="text-xs text-muted mt-1 block">Estimated kitchen prep time (optional).</span>
              )}
            </div>
          </div>

          {/* Description */}
          <div className="form-group">
            <label htmlFor="item-desc-input" className="form-label font-medium text-sm">
              Description (Optional)
            </label>
            <textarea
              id="item-desc-input"
              value={description}
              onChange={(e) => {
                setDescription(e.target.value);
                if (errors.description) setErrors((prev) => ({ ...prev, description: null }));
              }}
              placeholder="Ingredients, preparation details, allergen notices..."
              className={`textarea textarea-bordered w-full h-18 ${errors.description ? 'textarea-error' : ''}`}
              maxLength={1000}
              disabled={isSubmitting}
            />
            {errors.description && (
              <span className="text-error text-xs mt-1 block">{errors.description}</span>
            )}
          </div>

          {/* Image URL & Live Preview */}
          <div className="form-group">
            <label htmlFor="item-image-input" className="form-label font-medium text-sm">
              Food Image URL (Optional)
            </label>
            <input
              id="item-image-input"
              type="url"
              value={imageUrl}
              onChange={(e) => {
                setImageUrl(e.target.value);
                setImageLoadError(false);
                if (errors.imageUrl) setErrors((prev) => ({ ...prev, imageUrl: null }));
              }}
              placeholder="https://example.com/images/dosa.jpg"
              className={`input input-bordered w-full ${errors.imageUrl ? 'input-error' : ''}`}
              maxLength={500}
              disabled={isSubmitting}
            />
            {errors.imageUrl ? (
              <span className="text-error text-xs mt-1 block">{errors.imageUrl}</span>
            ) : (
              <span className="text-xs text-muted mt-1 block">
                Must start with http:// or https://. Remote image hosted externally.
              </span>
            )}

            {/* Live Image Preview / Fallback */}
            {imageUrl.trim() && isSafeImageUrl(imageUrl.trim()) && (
              <div className="mt-2 p-2 bg-base-200/50 rounded-lg flex items-center gap-3">
                <div className="w-14 h-14 rounded-md overflow-hidden bg-base-300 flex items-center justify-center border border-base-300 shrink-0">
                  {!imageLoadError ? (
                    <img
                      src={imageUrl.trim()}
                      alt="Preview"
                      className="w-full h-full object-cover"
                      onError={() => setImageLoadError(true)}
                    />
                  ) : (
                    <span className="text-xl text-muted" title="Image failed to load">
                      ⚠️
                    </span>
                  )}
                </div>
                <div className="text-xs">
                  <span className="font-semibold block">
                    {!imageLoadError ? 'Image Preview' : 'Image Load Failed'}
                  </span>
                  <span className="text-muted">
                    {!imageLoadError
                      ? 'Image verified and displays properly.'
                      : 'Remote URL returned an error or blocked hotlinking.'}
                  </span>
                </div>
              </div>
            )}
          </div>

          {/* Initial Availability Toggle */}
          <div className="form-group pt-1">
            <label className="label cursor-pointer justify-start gap-3 p-0">
              <input
                type="checkbox"
                checked={isAvailable}
                onChange={(e) => setIsAvailable(e.target.checked)}
                className="checkbox checkbox-primary"
                disabled={isSubmitting}
              />
              <div>
                <span className="label-text font-medium text-sm">Available for ordering</span>
                <span className="text-xs text-muted block">
                  When enabled, customers can discover and order this item if its category, counter, and canteen are active.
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
              disabled={isSubmitting || manageableCounters.length === 0}
            >
              {isSubmitting ? (
                <>
                  <span className="loading loading-spinner loading-xs mr-1"></span>
                  Creating...
                </>
              ) : (
                'Create Item'
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
