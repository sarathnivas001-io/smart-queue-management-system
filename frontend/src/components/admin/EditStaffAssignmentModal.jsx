/**
 * EditStaffAssignmentModal Component.
 *
 * Implements Stage 9.10.4 Task 10 (Assignment Editing) & Task 11 (Deactivation Safety):
 * - Displays read-only staff user identity (Name, Email, User ID).
 * - Modifies operational staff role between OPERATOR and CASHIER.
 * - Enforces MANAGER protection: Existing MANAGER assignments display locked notices preventing unauthorized modification.
 * - Allows counter reassignment (Canteen-wide or specific counter within the same canteen).
 * - Implements soft-deactivation with an explicit confirmation step explaining scoped permission revocation.
 * - Handles HTTP 409 scope conflicts and HTTP 403 role restrictions.
 */

import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { staffService } from '../../services/staffService.js';

export default function EditStaffAssignmentModal({
  isOpen,
  onClose,
  assignment,
  canteenId,
  counters = [],
  onSuccess,
}) {
  const { token, user: currentUser } = useAuth();

  const [selectedRole, setSelectedRole] = useState('OPERATOR');
  const [selectedCounterId, setSelectedCounterId] = useState('');
  const [isActive, setIsActive] = useState(true);

  // Deactivation confirmation state
  const [showDeactivateConfirm, setShowDeactivateConfirm] = useState(false);

  // Submission state
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);

  const boundCanteenIdRef = useRef(canteenId);

  // Sync form state when assignment loads
  useEffect(() => {
    if (isOpen && assignment) {
      setSelectedRole(assignment.staff_role || 'OPERATOR');
      setSelectedCounterId(assignment.counter_id !== null && assignment.counter_id !== undefined ? String(assignment.counter_id) : '');
      setIsActive(Boolean(assignment.is_active));
      setShowDeactivateConfirm(false);
      setIsSubmitting(false);
      setSubmitError(null);
      boundCanteenIdRef.current = canteenId;
    }
  }, [isOpen, assignment, canteenId]);

  // Invalidate if canteen changes while open
  useEffect(() => {
    if (isOpen && boundCanteenIdRef.current !== canteenId) {
      onClose();
    }
  }, [canteenId, isOpen, onClose]);

  // Escape key handler
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && isOpen && !isSubmitting) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, isSubmitting, onClose]);

  if (!isOpen || !assignment) return null;

  const isSuperAdmin = currentUser?.role === 'SUPER_ADMIN';
  const isManagerAssignment = assignment.staff_role === 'MANAGER';
  const isLocked = isManagerAssignment && !isSuperAdmin;

  const handleActiveToggle = (e) => {
    const checked = e.target.checked;
    setIsActive(checked);
    setSubmitError(null);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isLocked) return;

    // If currently active and user unchecks active status, prompt for confirmation
    if (assignment.is_active && !isActive && !showDeactivateConfirm) {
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
        staff_role: selectedRole,
        counter_id: selectedCounterId ? parseInt(selectedCounterId, 10) : null,
        is_active: Boolean(isActive),
      };

      const updated = await staffService.updateStaffAssignment(canteenId, assignment.id, payload, { token });
      if (onSuccess) {
        onSuccess(updated);
      }
      onClose();
    } catch (err) {
      console.error('[EditStaffAssignmentModal] Update failed:', err);
      if (err.status === 409) {
        setSubmitError(
          `A staff assignment with this scope configuration (${
            selectedCounterId ? `Counter #${selectedCounterId}` : 'Canteen-wide'
          }) already exists for this user.`
        );
      } else if (err.status === 403) {
        setSubmitError('Permission denied: You are not authorized to modify this assignment.');
      } else if (err.data && typeof err.data === 'object' && err.data.detail) {
        if (typeof err.data.detail === 'string') {
          setSubmitError(err.data.detail);
        } else if (Array.isArray(err.data.detail)) {
          setSubmitError(err.data.detail.map((d) => d.msg || JSON.stringify(d)).join(', '));
        } else {
          setSubmitError(JSON.stringify(err.data.detail));
        }
      } else {
        setSubmitError(err.message || 'Failed to update staff assignment.');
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
      aria-labelledby="edit-staff-title"
    >
      <div className="modal-card bg-surface border rounded-xl max-w-lg w-full p-6 shadow-2xl">
        {/* Modal Header */}
        <div className="modal-header flex items-center justify-between pb-3 border-b mb-4">
          <div className="flex items-center gap-2">
            <span className="text-xl">✏️👤</span>
            <div>
              <h3 id="edit-staff-title" className="text-lg font-bold leading-tight">
                Edit Staff Assignment
              </h3>
              <span className="text-xs text-muted">Assignment ID: #{assignment.id}</span>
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

        {/* Manager Protection Banner */}
        {isLocked && (
          <div className="alert alert-warning text-xs mb-4 p-3 border border-warning/40 bg-warning/10 rounded-lg flex items-start gap-2">
            <span className="text-base">🔒</span>
            <div>
              <span className="font-bold block">Protected Manager Assignment</span>
              <span>
                This staff member holds an administrative MANAGER assignment. Under least-privilege security policy,
                only a global SUPER_ADMIN can modify, reassign, or deactivate MANAGER assignments.
              </span>
            </div>
          </div>
        )}

        {submitError && (
          <div className="error-banner mb-4">
            <div className="error-title">Update Failed</div>
            <div className="error-message text-xs">{submitError}</div>
          </div>
        )}

        {/* Read-Only Staff Identity Card */}
        <div className="staff-identity-card p-3 bg-surface/70 border rounded-lg mb-4 text-xs">
          <div className="text-muted uppercase font-semibold text-[10px] mb-1">Assigned User Details</div>
          <div className="font-bold text-sm text-foreground">
            {assignment.user_full_name || `User #${assignment.user_id}`}
          </div>
          <div className="text-muted">
            {assignment.user_email || 'Email unavailable'} • User ID: #{assignment.user_id}
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Operational Role */}
          <div className="form-group">
            <label className="form-label text-sm font-semibold block mb-1" htmlFor="edit-role">
              Operational Role <span className="text-danger">*</span>
            </label>
            <select
              id="edit-role"
              className="form-select w-full text-sm"
              value={selectedRole}
              onChange={(e) => setSelectedRole(e.target.value)}
              disabled={isSubmitting || isLocked}
            >
              {isManagerAssignment ? (
                <option value="MANAGER">MANAGER (Full Operational & Administrative Role)</option>
              ) : (
                <>
                  <option value="OPERATOR">OPERATOR (Kitchen Preparation & Token Advancement)</option>
                  <option value="CASHIER">CASHIER (Read-Only Queue & Order Inquiries)</option>
                  {isSuperAdmin && <option value="MANAGER">MANAGER (Promote to Manager)</option>}
                </>
              )}
            </select>
          </div>

          {/* Scope Selection */}
          <div className="form-group">
            <label className="form-label text-sm font-semibold block mb-1" htmlFor="edit-counter">
              Assignment Scope <span className="text-danger">*</span>
            </label>
            <select
              id="edit-counter"
              className="form-select w-full text-sm"
              value={selectedCounterId}
              onChange={(e) => setSelectedCounterId(e.target.value)}
              disabled={isSubmitting || isLocked}
            >
              <option value="">Canteen-wide (All Counters)</option>
              {counters.map((ctr) => (
                <option key={ctr.id} value={ctr.id}>
                  Counter #{ctr.counter_number}: {ctr.name} {!ctr.is_active ? '(Inactive)' : ''}
                </option>
              ))}
            </select>
          </div>

          {/* Active Status Toggle */}
          <div className="form-group-checkbox border-t pt-3">
            <label className={`checkbox-label flex items-start gap-3 ${isLocked ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'}`}>
              <input
                type="checkbox"
                checked={isActive}
                onChange={handleActiveToggle}
                disabled={isSubmitting || isLocked}
                className="checkbox-input mt-1"
              />
              <div>
                <span className="font-semibold text-sm block">Active Assignment Status</span>
                <span className="text-xs text-muted block">
                  {isActive
                    ? 'Active: Staff member can authenticate and access this operational scope.'
                    : 'Deactivated: Operational permissions for this scope revoked immediately.'}
                </span>
              </div>
            </label>
          </div>

          {/* Deactivation Safety Notice & Confirmation (Task 11) */}
          {showDeactivateConfirm && (
            <div className="alert alert-warning text-xs p-3 rounded-lg border border-warning/40 bg-warning/10 space-y-2 animate-fade-in">
              <div className="flex items-center gap-1 font-bold text-warning-dark">
                <span>⚠️</span>
                <span>Confirm Assignment Deactivation</span>
              </div>
              <p>
                Deactivating the assignment for <strong>{assignment.user_full_name || `User #${assignment.user_id}`}</strong> ({assignment.staff_role}) has the following verified effects:
              </p>
              <ul className="list-disc pl-4 space-y-1 text-muted">
                <li>Immediate loss of REST queue and order processing permissions for this scope.</li>
                <li><strong>No account deletion:</strong> The staff user account and credentials remain fully intact.</li>
                <li><strong>Other assignments unaffected:</strong> If this user holds other active assignments, those remain valid.</li>
                <li><strong>No order disruption:</strong> Pre-existing orders, completed tickets, and session histories are preserved.</li>
                <li>The assignment can be reactivated by toggling this setting back on at any time.</li>
              </ul>
              <div className="flex justify-end gap-2 pt-2 border-t border-warning/20">
                <button
                  type="button"
                  onClick={() => {
                    setShowDeactivateConfirm(false);
                    setIsActive(true);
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

          {/* Modal Actions */}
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
              disabled={isSubmitting || isLocked}
            >
              {isSubmitting ? (
                <>
                  <span className="animate-spin text-xs">⏳</span> Saving Changes...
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
