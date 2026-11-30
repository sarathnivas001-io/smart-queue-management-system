/**
 * Canteen Overview Dashboard & Profile Management Page.
 *
 * Implements Stage 9.10.2 Task 7 (Summary Dashboard) and Task 8 (Profile Management):
 * - Live operational summary metric cards with failure isolation.
 * - Accurate totals derived from backend paginated endpoints.
 * - Profile inspection (ID, Code, Name, Location, Hours, Status, Timestamps).
 * - Profile editing form via PATCH /api/v1/canteens/{id} with Pydantic constraint validation.
 * - Deactivation safety confirmation modal with clear operational distinction.
 * - Role-based mutation gating (canManageCanteen enforcement).
 * - Freshness timestamp and manual snapshot refresh.
 */

import React, { useState, useEffect, useRef } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';

export default function CanteenOverview() {
  const { canteenId: routeCanteenId } = useParams();
  const { user } = useAuth();
  const {
    selectedCanteenId,
    selectedCanteen,
    canManageCanteen,
    dashboardMetrics,
    isLoadingCanteen,
    isLoadingMetrics,
    error,
    unauthorizedCanteenId,
    loadCanteenDetails,
    refreshDashboardMetrics,
    updateCanteenProfile,
    setSelectedCanteenIdDirect,
  } = useAdmin();

  // Route synchronization: when URL changes, load matching canteen
  useEffect(() => {
    if (routeCanteenId) {
      const parsedId = parseInt(routeCanteenId, 10);
      if (!isNaN(parsedId) && parsedId !== selectedCanteenId) {
        setSelectedCanteenIdDirect(parsedId);
        loadCanteenDetails(parsedId);
      }
    }
  }, [routeCanteenId, selectedCanteenId, loadCanteenDetails, setSelectedCanteenIdDirect]);

  // Edit Profile Form State
  const [isEditing, setIsEditing] = useState(false);
  const [formData, setFormData] = useState({
    name: '',
    location: '',
    opening_time: '',
    closing_time: '',
    is_active: true,
  });
  const [formErrors, setFormErrors] = useState({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState(null);
  const [mutationSuccess, setMutationSuccess] = useState(false);

  // Deactivation Confirmation Modal State
  const [showDeactivateModal, setShowDeactivateModal] = useState(false);

  // Sync form data when selectedCanteen loads or changes
  useEffect(() => {
    if (selectedCanteen) {
      setFormData({
        name: selectedCanteen.name || '',
        location: selectedCanteen.location || '',
        opening_time: selectedCanteen.opening_time ? selectedCanteen.opening_time.slice(0, 5) : '',
        closing_time: selectedCanteen.closing_time ? selectedCanteen.closing_time.slice(0, 5) : '',
        is_active: Boolean(selectedCanteen.is_active),
      });
      setFormErrors({});
      setMutationError(null);
      setMutationSuccess(false);
    }
  }, [selectedCanteen]);

  // Validation function matching backend Pydantic constraints
  const validateForm = () => {
    const errors = {};
    const trimmedName = formData.name.trim();

    if (!trimmedName) {
      errors.name = 'Canteen name is required.';
    } else if (trimmedName.length > 150) {
      errors.name = 'Canteen name must not exceed 150 characters.';
    }

    if (formData.location && formData.location.length > 255) {
      errors.location = 'Location must not exceed 255 characters.';
    }

    // Time validation (HH:MM or HH:MM:SS)
    const timeRegex = /^([01]\d|2[0-3]):([0-5]\d)(:([0-5]\d))?$/;
    if (formData.opening_time && !timeRegex.test(formData.opening_time)) {
      errors.opening_time = 'Invalid opening time format (expected HH:MM).';
    }
    if (formData.closing_time && !timeRegex.test(formData.closing_time)) {
      errors.closing_time = 'Invalid closing time format (expected HH:MM).';
    }

    setFormErrors(errors);
    return Object.keys(errors).length === 0;
  };

  const handleInputChange = (e) => {
    const { name, value, type, checked } = e.target;
    setFormData((prev) => ({
      ...prev,
      [name]: type === 'checkbox' ? checked : value,
    }));
    // Clear field-specific error on change
    if (formErrors[name]) {
      setFormErrors((prev) => ({ ...prev, [name]: null }));
    }
    setMutationError(null);
    setMutationSuccess(false);
  };

  const handleFormSubmit = async (e) => {
    e.preventDefault();
    if (!validateForm()) return;

    // If attempting to deactivate, intercept with confirmation modal
    if (selectedCanteen?.is_active && !formData.is_active && !showDeactivateModal) {
      setShowDeactivateModal(true);
      return;
    }

    submitProfileUpdate();
  };

  const submitProfileUpdate = async () => {
    setIsSubmitting(true);
    setMutationError(null);
    setMutationSuccess(false);

    try {
      const payload = {
        name: formData.name.trim(),
        location: formData.location.trim() || null,
        opening_time: formData.opening_time ? `${formData.opening_time}:00`.slice(0, 8) : null,
        closing_time: formData.closing_time ? `${formData.closing_time}:00`.slice(0, 8) : null,
        is_active: Boolean(formData.is_active),
      };

      await updateCanteenProfile(payload);
      setMutationSuccess(true);
      setIsEditing(false);
      setShowDeactivateModal(false);
    } catch (err) {
      console.error('[CanteenOverview] Update failed:', err);
      if (err.data && typeof err.data === 'object' && err.data.detail) {
        if (typeof err.data.detail === 'string') {
          setMutationError(err.data.detail);
        } else if (Array.isArray(err.data.detail)) {
          setMutationError(err.data.detail.map((d) => d.msg || JSON.stringify(d)).join(', '));
        } else {
          setMutationError(JSON.stringify(err.data.detail));
        }
      } else {
        setMutationError(err.message || 'Failed to update canteen profile.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  // 1. Loading State
  if (isLoadingCanteen && !selectedCanteen) {
    return (
      <div className="portal-content">
        <div className="loading-state">
          <div className="loading-spinner"></div>
          <p className="loading-text">Loading canteen overview and metrics...</p>
        </div>
      </div>
    );
  }

  // 2. Unauthorized or Error State
  if (error && !selectedCanteen) {
    return (
      <div className="portal-content">
        <div className="error-banner">
          <div className="error-title">
            {unauthorizedCanteenId ? 'Unauthorized Canteen Access' : 'Canteen Unavailable'}
          </div>
          <div className="error-message">{error}</div>
          <div className="mt-4 flex gap-3">
            <Link to="/admin" className="btn btn-primary btn-sm">
              Return to Dashboard
            </Link>
          </div>
        </div>
      </div>
    );
  }

  if (!selectedCanteen) {
    return (
      <div className="portal-content">
        <div className="empty-state">
          <p>Please select a canteen to view its overview.</p>
        </div>
      </div>
    );
  }

  const canteenBase = `/admin/canteens/${selectedCanteen.id}`;

  return (
    <div className="portal-content canteen-overview-page">
      {/* 1. Header & Quick Actions */}
      <div className="portal-content-header flex justify-between items-start flex-wrap gap-4">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <h2 className="portal-content-title text-2xl font-bold">{selectedCanteen.name}</h2>
            <span className="badge badge-subtle text-xs">Code: {selectedCanteen.code}</span>
            <span className={`status-pill ${selectedCanteen.is_active ? 'connected' : 'error'}`}>
              {selectedCanteen.is_active ? 'Active' : 'Deactivated'}
            </span>
          </div>
          <p className="portal-content-subtitle text-sm text-muted">
            {selectedCanteen.location || 'No physical location specified'} • Operating Hours:{' '}
            {selectedCanteen.opening_time ? selectedCanteen.opening_time.slice(0, 5) : '00:00'} –{' '}
            {selectedCanteen.closing_time ? selectedCanteen.closing_time.slice(0, 5) : '23:59'}
          </p>
        </div>

        <div className="header-actions flex items-center gap-3">
          <button
            onClick={refreshDashboardMetrics}
            disabled={isLoadingMetrics}
            className="btn btn-outline btn-sm flex items-center gap-1"
            title="Refresh dashboard summary metrics"
          >
            <span className={isLoadingMetrics ? 'animate-spin' : ''}>🔄</span>
            {isLoadingMetrics ? 'Refreshing...' : 'Refresh Metrics'}
          </button>

          {canManageCanteen ? (
            <button
              onClick={() => {
                setIsEditing(!isEditing);
                setMutationError(null);
                setMutationSuccess(false);
              }}
              className={`btn btn-sm ${isEditing ? 'btn-secondary' : 'btn-primary'}`}
            >
              {isEditing ? 'Cancel Edit' : 'Edit Canteen Settings'}
            </button>
          ) : (
            <span
              className="badge badge-warning text-xs cursor-help"
              title="Only users holding an active MANAGER assignment can modify canteen settings."
            >
              🔒 View-Only (Requires Manager Role)
            </span>
          )}
        </div>
      </div>

      {/* Success Notification */}
      {mutationSuccess && (
        <div className="alert alert-success mb-4 flex justify-between items-center">
          <span>✓ Canteen operational profile updated successfully!</span>
          <button onClick={() => setMutationSuccess(false)} className="btn btn-subtle btn-xs">
            ✕
          </button>
        </div>
      )}

      {/* Mutation Error Notification */}
      {mutationError && (
        <div className="error-banner mb-4">
          <div className="error-title">Update Failed</div>
          <div className="error-message">{mutationError}</div>
        </div>
      )}

      {/* 2. Canteen Profile Edit Form (Toggled via Edit Button) */}
      {isEditing && (
        <div className="canteen-edit-card mb-6 p-6 border rounded-lg bg-surface">
          <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
            <span>⚙️</span> Edit Canteen Profile & Operational Settings
          </h3>
          <form onSubmit={handleFormSubmit} className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="form-group">
                <label className="form-label" htmlFor="name">
                  Canteen Name <span className="text-danger">*</span>
                </label>
                <input
                  id="name"
                  name="name"
                  type="text"
                  className={`form-input ${formErrors.name ? 'input-error' : ''}`}
                  value={formData.name}
                  onChange={handleInputChange}
                  placeholder="e.g. Campus Central Cafeteria"
                  maxLength={150}
                  required
                />
                {formErrors.name && <span className="form-error-msg">{formErrors.name}</span>}
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="code">
                  Canteen Code <span className="text-muted text-xs">(Read-Only System Identifier)</span>
                </label>
                <input
                  id="code"
                  type="text"
                  className="form-input bg-disabled cursor-not-allowed text-muted"
                  value={selectedCanteen.code}
                  disabled
                  readOnly
                />
              </div>

              <div className="form-group md:col-span-2">
                <label className="form-label" htmlFor="location">
                  Location / Building Description
                </label>
                <input
                  id="location"
                  name="location"
                  type="text"
                  className={`form-input ${formErrors.location ? 'input-error' : ''}`}
                  value={formData.location}
                  onChange={handleInputChange}
                  placeholder="e.g. Building 4, Ground Floor West Wing"
                  maxLength={255}
                />
                {formErrors.location && <span className="form-error-msg">{formErrors.location}</span>}
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="opening_time">
                  Opening Time (HH:MM)
                </label>
                <input
                  id="opening_time"
                  name="opening_time"
                  type="time"
                  className={`form-input ${formErrors.opening_time ? 'input-error' : ''}`}
                  value={formData.opening_time}
                  onChange={handleInputChange}
                />
                {formErrors.opening_time && <span className="form-error-msg">{formErrors.opening_time}</span>}
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="closing_time">
                  Closing Time (HH:MM)
                </label>
                <input
                  id="closing_time"
                  name="closing_time"
                  type="time"
                  className={`form-input ${formErrors.closing_time ? 'input-error' : ''}`}
                  value={formData.closing_time}
                  onChange={handleInputChange}
                />
                {formErrors.closing_time && <span className="form-error-msg">{formErrors.closing_time}</span>}
              </div>
            </div>

            {/* Administrative Active Toggle */}
            <div className="form-group-checkbox border-t pt-4">
              <label className="checkbox-label flex items-start gap-3 cursor-pointer">
                <input
                  type="checkbox"
                  name="is_active"
                  checked={formData.is_active}
                  onChange={handleInputChange}
                  className="checkbox-input mt-1"
                />
                <div>
                  <span className="font-semibold block">Administrative Active Status</span>
                  <span className="text-xs text-muted block">
                    When active, customers can discover this canteen and place orders. Unchecking deactivates
                    customer visibility while preserving existing active sessions and historical reports.
                  </span>
                </div>
              </label>
            </div>

            <div className="form-actions flex justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={() => setIsEditing(false)}
                className="btn btn-secondary btn-sm"
                disabled={isSubmitting}
              >
                Cancel
              </button>
              <button type="submit" className="btn btn-primary btn-sm" disabled={isSubmitting}>
                {isSubmitting ? 'Saving Changes...' : 'Save Canteen Settings'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* 3. Operational Summary Metric Cards (Task 7) */}
      <div className="metrics-section mb-6">
        <div className="metrics-header flex justify-between items-center mb-3">
          <h3 className="section-title text-base font-bold">Operational Status & Snapshot Metrics</h3>
          {dashboardMetrics?.lastRefreshedAt && (
            <span className="text-xs text-muted">
              Last Snapshot:{' '}
              {new Date(dashboardMetrics.lastRefreshedAt).toLocaleTimeString([], {
                hour: '2-digit',
                minute: '2-digit',
                second: '2-digit',
              })}
            </span>
          )}
        </div>

        <div className="portal-cards-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {/* Metric 1: Counters */}
          <div className="portal-card-box metric-card">
            <div className="card-box-header flex justify-between items-center mb-1">
              <span className="text-xs font-semibold text-muted uppercase tracking-wider">Counters</span>
              <span className="metric-icon">🔢</span>
            </div>
            <div className="metric-value text-3xl font-extrabold mb-1">
              {isLoadingMetrics ? (
                <span className="text-muted text-lg">Loading...</span>
              ) : dashboardMetrics?.totalCounters !== null && dashboardMetrics?.totalCounters !== undefined ? (
                dashboardMetrics.totalCounters
              ) : (
                <span className="text-muted text-lg">Unavailable</span>
              )}
            </div>
            <div className="metric-subtext text-xs text-muted flex items-center gap-1">
              <span className="status-dot connected"></span>
              <span>
                {dashboardMetrics?.activeCounters !== null && dashboardMetrics?.activeCounters !== undefined
                  ? `${dashboardMetrics.activeCounters} active & open`
                  : 'Status unavailable'}
              </span>
            </div>
          </div>

          {/* Metric 2: Service Sessions */}
          <div className="portal-card-box metric-card">
            <div className="card-box-header flex justify-between items-center mb-1">
              <span className="text-xs font-semibold text-muted uppercase tracking-wider">Active Sessions</span>
              <span className="metric-icon">⏱️</span>
            </div>
            <div className="metric-value text-3xl font-extrabold mb-1">
              {isLoadingMetrics ? (
                <span className="text-muted text-lg">Loading...</span>
              ) : dashboardMetrics?.activeSessionsCount !== null && dashboardMetrics?.activeSessionsCount !== undefined ? (
                dashboardMetrics.activeSessionsCount
              ) : (
                <span className="text-muted text-lg">Unavailable</span>
              )}
            </div>
            <div className="metric-subtext text-xs text-muted flex items-center gap-1">
              <span>Fulfilling tokens currently</span>
            </div>
          </div>

          {/* Metric 3: Waiting Orders */}
          <div className="portal-card-box metric-card">
            <div className="card-box-header flex justify-between items-center mb-1">
              <span className="text-xs font-semibold text-muted uppercase tracking-wider">Waiting Orders</span>
              <span className="metric-icon">👥</span>
            </div>
            <div className="metric-value text-3xl font-extrabold mb-1">
              {isLoadingMetrics ? (
                <span className="text-muted text-lg">Loading...</span>
              ) : dashboardMetrics?.totalWaitingOrders !== null && dashboardMetrics?.totalWaitingOrders !== undefined ? (
                dashboardMetrics.totalWaitingOrders
              ) : (
                <span className="text-muted text-lg">Unavailable</span>
              )}
            </div>
            <div className="metric-subtext text-xs text-muted">Across all active counter queues</div>
          </div>

          {/* Metric 4: Menu Items */}
          <div className="portal-card-box metric-card">
            <div className="card-box-header flex justify-between items-center mb-1">
              <span className="text-xs font-semibold text-muted uppercase tracking-wider">Menu Items</span>
              <span className="metric-icon">🍔</span>
            </div>
            <div className="metric-value text-3xl font-extrabold mb-1">
              {isLoadingMetrics ? (
                <span className="text-muted text-lg">Loading...</span>
              ) : dashboardMetrics?.totalMenuItems !== null && dashboardMetrics?.totalMenuItems !== undefined ? (
                dashboardMetrics.totalMenuItems
              ) : (
                <span className="text-muted text-lg">Unavailable</span>
              )}
            </div>
            <div className="metric-subtext text-xs text-muted flex items-center gap-1">
              <span>
                {dashboardMetrics?.availableMenuItems !== null && dashboardMetrics?.availableMenuItems !== undefined
                  ? `${dashboardMetrics.availableMenuItems} marked available`
                  : 'Availability unavailable'}
              </span>
            </div>
          </div>
        </div>

        {/* Secondary Metric Bar */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4">
          {/* Menu Categories */}
          <div className="portal-card-box p-4 flex items-center justify-between">
            <div>
              <div className="text-xs text-muted uppercase font-semibold">Menu Categories</div>
              <div className="text-xl font-bold mt-1">
                {isLoadingMetrics
                  ? '...'
                  : dashboardMetrics?.totalCategories !== null && dashboardMetrics?.totalCategories !== undefined
                  ? `${dashboardMetrics.totalCategories} Categories`
                  : 'Unavailable'}
              </div>
            </div>
            <Link to={`${canteenBase}/categories`} className="btn btn-outline btn-xs">
              View Categories &rarr;
            </Link>
          </div>

          {/* Staff Roster */}
          <div className="portal-card-box p-4 flex items-center justify-between">
            <div>
              <div className="text-xs text-muted uppercase font-semibold">Staff Assigned</div>
              <div className="text-xl font-bold mt-1">
                {isLoadingMetrics ? (
                  '...'
                ) : dashboardMetrics?.errors?.staff ? (
                  <span className="text-xs text-warning">{dashboardMetrics.errors.staff}</span>
                ) : dashboardMetrics?.totalStaffAssignments !== null && dashboardMetrics?.totalStaffAssignments !== undefined ? (
                  `${dashboardMetrics?.activeStaffAssignments ?? 0} active (${dashboardMetrics?.totalStaffAssignments} total)`
                ) : (
                  <span className="text-muted">Unavailable</span>
                )}
              </div>
            </div>
            <Link to={`${canteenBase}/staff`} className="btn btn-outline btn-xs">
              Manage Staff &rarr;
            </Link>
          </div>
        </div>
      </div>

      {/* 4. Quick Action & Module Navigation Cards */}
      <div className="quick-nav-section mb-6">
        <h3 className="section-title text-base font-bold mb-3">Management Domains</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          <Link to={`${canteenBase}/counters`} className="portal-card-box hover:border-primary transition p-4">
            <div className="flex items-center gap-2 mb-2">
              <span className="text-2xl">🔢</span>
              <h4 className="font-bold">Counter Management</h4>
            </div>
            <p className="text-xs text-muted mb-3">
              Configure counter sequence numbers, assign fulfillment zones, and monitor counter statuses.
            </p>
            <span className="text-xs text-primary font-semibold">Open Counters &rarr;</span>
          </Link>

          <Link to={`${canteenBase}/menu`} className="portal-card-box hover:border-primary transition p-4">
            <div className="flex items-center gap-2 mb-2">
              <span className="text-2xl">🍔</span>
              <h4 className="font-bold">Menu & Food Items</h4>
            </div>
            <p className="text-xs text-muted mb-3">
              Manage catalog items, update monetary pricing, and toggle real-time food availability.
            </p>
            <span className="text-xs text-primary font-semibold">Open Menu Catalog &rarr;</span>
          </Link>

          <Link to={`${canteenBase}/sessions`} className="portal-card-box hover:border-primary transition p-4">
            <div className="flex items-center gap-2 mb-2">
              <span className="text-2xl">⏱️</span>
              <h4 className="font-bold">Service Sessions</h4>
            </div>
            <p className="text-xs text-muted mb-3">
              Start daily service sessions for counters, initialize queue token sequences, or close sessions.
            </p>
            <span className="text-xs text-primary font-semibold">Open Session Manager &rarr;</span>
          </Link>
        </div>
      </div>

      {/* 5. Canteen Details Inspection Card (Task 8 Read-Only Section) */}
      <div className="portal-card-box p-6 mb-6">
        <div className="flex justify-between items-center mb-4">
          <h3 className="text-base font-bold flex items-center gap-2">
            <span>ℹ️</span> Canteen Administrative Records
          </h3>
          <span className="text-xs text-muted">ID: #{selectedCanteen.id}</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-sm">
          <div>
            <span className="text-xs text-muted block">Canteen Code</span>
            <span className="font-mono font-bold text-base">{selectedCanteen.code}</span>
          </div>

          <div>
            <span className="text-xs text-muted block">Physical Campus Location</span>
            <span>{selectedCanteen.location || 'Not specified'}</span>
          </div>

          <div>
            <span className="text-xs text-muted block">Administrative Status</span>
            <span className={selectedCanteen.is_active ? 'text-success font-semibold' : 'text-danger font-semibold'}>
              {selectedCanteen.is_active ? '● Administratively Active' : '● Deactivated'}
            </span>
          </div>

          <div>
            <span className="text-xs text-muted block">Operating Opening Time</span>
            <span>{selectedCanteen.opening_time ? selectedCanteen.opening_time.slice(0, 5) : 'Unset'}</span>
          </div>

          <div>
            <span className="text-xs text-muted block">Operating Closing Time</span>
            <span>{selectedCanteen.closing_time ? selectedCanteen.closing_time.slice(0, 5) : 'Unset'}</span>
          </div>

          <div>
            <span className="text-xs text-muted block">Record Created</span>
            <span className="text-xs text-muted">
              {selectedCanteen.created_at ? new Date(selectedCanteen.created_at).toLocaleDateString() : 'N/A'}
            </span>
          </div>
        </div>
      </div>

      {/* 6. Deactivation Safety Confirmation Modal (Task 8 Confirmation Requirement) */}
      {showDeactivateModal && (
        <div className="modal-backdrop fixed inset-0 bg-black/60 flex items-center justify-center p-4 z-50">
          <div className="modal-card bg-surface border rounded-xl max-w-md w-full p-6 shadow-2xl">
            <div className="modal-header flex items-center gap-2 text-danger mb-3">
              <span className="text-2xl">⚠️</span>
              <h3 className="text-lg font-bold">Confirm Canteen Deactivation</h3>
            </div>

            <p className="text-sm text-muted mb-4">
              You are about to deactivate <strong>{selectedCanteen.name}</strong>.
            </p>

            <div className="alert alert-warning text-xs mb-4 space-y-1">
              <p>
                <strong>Operational Effects:</strong>
              </p>
              <ul className="list-disc pl-4 space-y-1">
                <li>Customers will immediately be unable to discover this canteen or place new orders.</li>
                <li>Existing active counter sessions and already-placed orders remain active: kitchen staff can advance statuses (In Preparation, Ready, Completed) and serve tokens. Customers can track existing orders.</li>
                <li>Administrators retain full management access and can reactivate this canteen at any time.</li>
              </ul>
            </div>

            <div className="modal-actions flex justify-end gap-3">
              <button
                type="button"
                onClick={() => {
                  setShowDeactivateModal(false);
                  setFormData((prev) => ({ ...prev, is_active: true }));
                }}
                className="btn btn-secondary btn-sm"
                disabled={isSubmitting}
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={submitProfileUpdate}
                className="btn btn-danger btn-sm"
                disabled={isSubmitting}
              >
                {isSubmitting ? 'Deactivating...' : 'Confirm Deactivation'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
