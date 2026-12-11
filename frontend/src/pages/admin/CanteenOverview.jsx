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
import AppIcon from '../../components/AppIcon.jsx';
import ModalShell from '../../components/ModalShell.jsx';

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
      <div className="portal-content sqms-ops-page sqms-admin-page">
        <div className="loading-state">
          <div className="loading-spinner"></div>
          <p className="loading-text">Loading overview...</p>
        </div>
      </div>
    );
  }

  // 2. Unauthorized or Error State
  if (error && !selectedCanteen) {
    return (
      <div className="portal-content sqms-ops-page sqms-admin-page">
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
      <div className="portal-content sqms-ops-page sqms-admin-page">
        <div className="empty-state">
          <p>Select a canteen to continue.</p>
        </div>
      </div>
    );
  }

  const canteenBase = `/admin/canteens/${selectedCanteen.id}`;

  return (
    <div className="portal-content canteen-overview-page sqms-ops-page sqms-admin-page">
      {/* 1. Header & Quick Actions */}
      <div className="portal-content-header canteen-overview-header">
        <div className="canteen-overview-heading">
          <div className="canteen-overview-title-row">
            <h2 className="portal-content-title text-2xl font-bold">{selectedCanteen.name}</h2>
            <span className="badge badge-subtle text-xs">Code: {selectedCanteen.code}</span>
            <span className={`status-pill ${selectedCanteen.is_active ? 'connected' : 'error'}`}>
              {selectedCanteen.is_active ? 'Active' : 'Deactivated'}
            </span>
          </div>
          <p className="portal-content-subtitle canteen-overview-subtitle">
            {selectedCanteen.location || 'Location not set'} • Hours:{' '}
            {selectedCanteen.opening_time ? selectedCanteen.opening_time.slice(0, 5) : '00:00'} –{' '}
            {selectedCanteen.closing_time ? selectedCanteen.closing_time.slice(0, 5) : '23:59'}
          </p>
          <span className="sqms-admin-date">
            {new Intl.DateTimeFormat(undefined, { weekday: 'long', month: 'long', day: 'numeric' }).format(new Date())}
          </span>
        </div>

        <div className="header-actions canteen-overview-actions">
          <button
            onClick={refreshDashboardMetrics}
            disabled={isLoadingMetrics}
            className="btn btn-outline btn-sm flex items-center gap-1"
            title="Refresh overview"
          >
            <AppIcon name="refresh" size={15} className={isLoadingMetrics ? 'animate-spin' : ''} />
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
              title="A canteen manager can edit these settings."
            >
                View-Only (Requires Manager Role)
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
        <div className="canteen-edit-card canteen-overview-edit">
          <h3 className="canteen-overview-edit-title">
            <AppIcon name="edit" size={18} /> Edit canteen
          </h3>
          <form onSubmit={handleFormSubmit} className="space-y-4">
            <div className="canteen-overview-form-grid">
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
                  Canteen code <span className="text-muted text-xs">(read-only)</span>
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

              <div className="form-group canteen-overview-form-wide">
                <label className="form-label" htmlFor="location">
                  Location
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
                  Opening time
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
                  Closing time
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
                  <span className="font-semibold block">Active</span>
                  <span className="text-xs text-muted block">
                    Customers can find active canteens and place orders.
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
                {isSubmitting ? 'Saving...' : 'Save changes'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* 3. Operational Summary Metric Cards (Task 7) */}
      <div className="metrics-section canteen-overview-metrics">
        <div className="metrics-header canteen-overview-section-header">
          <h3 className="section-title">Canteen status</h3>
          {dashboardMetrics?.lastRefreshedAt && (
            <span className="text-xs text-muted">
              Last updated{' '}
              {new Date(dashboardMetrics.lastRefreshedAt).toLocaleTimeString([], {
                hour: '2-digit',
                minute: '2-digit',
                second: '2-digit',
              })}
            </span>
          )}
        </div>

        <div className="portal-cards-grid canteen-overview-metric-grid">
          {/* Metric 1: Counters */}
          <div className="portal-card-box metric-card">
            <div className="card-box-header canteen-overview-metric-header">
              <span className="canteen-overview-metric-label">Counters</span>
              <span className="metric-icon"><AppIcon name="counter" /></span>
            </div>
            <div className="metric-value canteen-overview-metric-value">
              {isLoadingMetrics ? (
                <span className="text-muted text-lg">Loading...</span>
              ) : dashboardMetrics?.totalCounters !== null && dashboardMetrics?.totalCounters !== undefined ? (
                dashboardMetrics.totalCounters
              ) : (
                <span className="text-muted text-lg">Unavailable</span>
              )}
            </div>
            <div className="metric-subtext canteen-overview-metric-subtext">
              <span className="status-dot connected"></span>
              <span>
                {dashboardMetrics?.activeCounters !== null && dashboardMetrics?.activeCounters !== undefined
                  ? `${dashboardMetrics.activeCounters} active`
                  : 'Status unavailable'}
              </span>
            </div>
          </div>

          {/* Metric 2: Service Sessions */}
          <div className="portal-card-box metric-card">
            <div className="card-box-header canteen-overview-metric-header">
              <span className="canteen-overview-metric-label">Active Sessions</span>
              <span className="metric-icon"><AppIcon name="sessions" /></span>
            </div>
            <div className="metric-value canteen-overview-metric-value">
              {isLoadingMetrics ? (
                <span className="text-muted text-lg">Loading...</span>
              ) : dashboardMetrics?.activeSessionsCount !== null && dashboardMetrics?.activeSessionsCount !== undefined ? (
                dashboardMetrics.activeSessionsCount
              ) : (
                <span className="text-muted text-lg">Unavailable</span>
              )}
            </div>
            <div className="metric-subtext canteen-overview-metric-subtext">
            </div>
          </div>

          {/* Metric 3: Waiting Orders */}
          <div className="portal-card-box metric-card">
            <div className="card-box-header canteen-overview-metric-header">
              <span className="canteen-overview-metric-label">Waiting Orders</span>
              <span className="metric-icon"><AppIcon name="staff" /></span>
            </div>
            <div className="metric-value canteen-overview-metric-value">
              {isLoadingMetrics ? (
                <span className="text-muted text-lg">Loading...</span>
              ) : dashboardMetrics?.totalWaitingOrders !== null && dashboardMetrics?.totalWaitingOrders !== undefined ? (
                dashboardMetrics.totalWaitingOrders
              ) : (
                <span className="text-muted text-lg">Unavailable</span>
              )}
            </div>
          </div>

          {/* Metric 4: Menu Items */}
          <div className="portal-card-box metric-card">
            <div className="card-box-header canteen-overview-metric-header">
              <span className="canteen-overview-metric-label">Menu Items</span>
              <span className="metric-icon"><AppIcon name="food" /></span>
            </div>
            <div className="metric-value canteen-overview-metric-value">
              {isLoadingMetrics ? (
                <span className="text-muted text-lg">Loading...</span>
              ) : dashboardMetrics?.totalMenuItems !== null && dashboardMetrics?.totalMenuItems !== undefined ? (
                dashboardMetrics.totalMenuItems
              ) : (
                <span className="text-muted text-lg">Unavailable</span>
              )}
            </div>
            <div className="metric-subtext canteen-overview-metric-subtext">
              <span>
                {dashboardMetrics?.availableMenuItems !== null && dashboardMetrics?.availableMenuItems !== undefined
                  ? `${dashboardMetrics.availableMenuItems} marked available`
                  : 'Availability unavailable'}
              </span>
            </div>
          </div>
        </div>

        {/* Secondary Metric Bar */}
        <div className="canteen-overview-resource-grid">
          {/* Menu Categories */}
          <div className="portal-card-box canteen-overview-resource-card">
            <div className="canteen-overview-resource-content">
              <div className="canteen-overview-resource-label">Menu Categories</div>
              <div className="canteen-overview-resource-value">
                {isLoadingMetrics
                  ? '...'
                  : dashboardMetrics?.totalCategories !== null && dashboardMetrics?.totalCategories !== undefined
                  ? `${dashboardMetrics.totalCategories} Categories`
                  : 'Unavailable'}
              </div>
            </div>
            <Link to={`${canteenBase}/categories`} className="btn btn-outline btn-xs">
              View Categories
            </Link>
          </div>

          {/* Staff Roster */}
          <div className="portal-card-box canteen-overview-resource-card">
            <div className="canteen-overview-resource-content">
              <div className="canteen-overview-resource-label">Staff Assigned</div>
              <div className="canteen-overview-resource-value">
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
              Manage Staff
            </Link>
          </div>
        </div>
      </div>

      {/* 4. Quick Action & Module Navigation Cards */}
      <div className="quick-nav-section canteen-overview-section">
        <h3 className="section-title">Management Domains</h3>
        <div className="canteen-overview-management-grid">
          <Link to={`${canteenBase}/counters`} className="portal-card-box canteen-overview-management-card">
            <div className="canteen-overview-management-heading">
              <AppIcon name="counter" size={23} className="text-primary" />
              <h4 className="font-bold">Counter Management</h4>
            </div>
            <p className="canteen-overview-management-copy">
              Manage counters, menu items, staff and sessions.
            </p>
            <span className="text-xs text-primary font-semibold">Open Counters </span>
          </Link>

          <Link to={`${canteenBase}/menu`} className="portal-card-box canteen-overview-management-card">
            <div className="canteen-overview-management-heading">
              <AppIcon name="food" size={23} className="text-primary" />
              <h4 className="font-bold">Menu & Food Items</h4>
            </div>
            <p className="canteen-overview-management-copy">
              Manage catalog items, update monetary pricing, and toggle real-time food availability.
            </p>
            <span className="text-xs text-primary font-semibold">Open Menu Catalog </span>
          </Link>

          <Link to={`${canteenBase}/sessions`} className="portal-card-box canteen-overview-management-card">
            <div className="canteen-overview-management-heading">
              <AppIcon name="sessions" size={23} className="text-primary" />
              <h4 className="font-bold">Service Sessions</h4>
            </div>
            <p className="canteen-overview-management-copy">
              Start daily service sessions for counters, initialize queue token sequences, or close sessions.
            </p>
            <span className="text-xs text-primary font-semibold">Open Session Manager </span>
          </Link>
        </div>
      </div>

      {/* 5. Canteen Details Inspection Card (Task 8 Read-Only Section) */}
      <div className="portal-card-box canteen-overview-records-card">
        <div className="canteen-overview-records-header">
          <h3>
            <AppIcon name="info" size={18} /> Canteen details
          </h3>
          <span className="text-xs text-muted">ID: {selectedCanteen.id}</span>
        </div>

        <div className="canteen-overview-records-grid">
          <div>
            <span className="text-xs text-muted block">Canteen Code</span>
            <span className="font-mono font-bold text-base">{selectedCanteen.code}</span>
          </div>

          <div>
            <span className="text-xs text-muted block">Location</span>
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
        <ModalShell size="standard" onClose={() => { setShowDeactivateModal(false); setFormData((prev) => ({ ...prev, is_active: true })); }} disableDismiss={isSubmitting} ariaLabelledBy="deactivate-canteen-title">
            <div className="modal-header flex items-center gap-2 text-danger">
              <AppIcon name="alert" size={24} />
              <h3 id="deactivate-canteen-title" className="text-lg font-bold">Confirm Canteen Deactivation</h3>
            </div>

          <div className="modal-body space-y-4">
            <p className="text-sm text-muted">
              You are about to deactivate <strong>{selectedCanteen.name}</strong>.
            </p>

            <div className="alert alert-warning text-xs space-y-1">
              <p>
                <strong>What changes:</strong>
              </p>
              <ul className="list-disc pl-4 space-y-1">
                <li>Customers cannot find this canteen or place new orders.</li>
                <li>Staff can finish existing orders. Customers can still track them.</li>
                <li>You can reactivate the canteen at any time.</li>
              </ul>
            </div>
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
        </ModalShell>
      )}
    </div>
  );
}
