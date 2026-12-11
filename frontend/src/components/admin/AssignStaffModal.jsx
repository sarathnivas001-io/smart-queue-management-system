/**
 * AssignStaffModal Component.
 *
 * Implements Stage 9.10.4 Task 9 (Staff Assignment Creation):
 * - Step 1: Exact-email candidate lookup via GET /canteens/{id}/staff/candidates.
 *   Discovers eligible active STAFF or CANTEEN_ADMIN accounts without guessing numeric user IDs.
 * - Step 2: Operational role selection restricted to OPERATOR and CASHIER (MANAGER restricted to Super Admin).
 * - Step 3: Scope selection (Canteen-wide or specific counter within the selected canteen).
 * - Step 4: Submission to POST /canteens/{id}/staff with error and conflict handling.
 * - Dynamic invalidation when lookup email changes or canteen switches.
 */

import React, { useState, useEffect, useRef } from 'react';
import AppIcon from '../AppIcon.jsx';
import counterDisplayName from '../../utils/counterDisplayName.js';
import ModalShell from '../ModalShell.jsx';
import { useAuth } from '../../context/AuthContext.jsx';
import { staffService } from '../../services/staffService.js';

export default function AssignStaffModal({ isOpen, onClose, canteenId, counters = [], onSuccess }) {
  const { token, user: currentUser } = useAuth();

  // Form State
  const [emailInput, setEmailInput] = useState('');
  const [candidate, setCandidate] = useState(null);
  const [selectedRole, setSelectedRole] = useState('OPERATOR');
  const [selectedCounterId, setSelectedCounterId] = useState(''); // '' means null / canteen-wide

  // UI States
  const [isLookingUp, setIsLookingUp] = useState(false);
  const [lookupError, setLookupError] = useState(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);

  const emailInputRef = useRef(null);
  const boundCanteenIdRef = useRef(canteenId);

  // Reset form when modal opens or closes
  useEffect(() => {
    if (isOpen) {
      setEmailInput('');
      setCandidate(null);
      setSelectedRole('OPERATOR');
      setSelectedCounterId('');
      setIsLookingUp(false);
      setLookupError(null);
      setIsSubmitting(false);
      setSubmitError(null);
      boundCanteenIdRef.current = canteenId;

      setTimeout(() => {
        emailInputRef.current?.focus();
      }, 50);
    }
  }, [isOpen, canteenId]);

  // Invalidate if canteenId changes while open
  useEffect(() => {
    if (isOpen && boundCanteenIdRef.current !== canteenId) {
      onClose();
    }
  }, [canteenId, isOpen, onClose]);

  if (!isOpen) return null;

  // Step 1: Candidate Lookup by Email
  const handleLookup = async (e) => {
    e?.preventDefault();
    const cleanEmail = emailInput.trim();
    if (!cleanEmail || !cleanEmail.includes('@')) {
      setLookupError('Please enter a valid email address.');
      setCandidate(null);
      return;
    }

    setIsLookingUp(true);
    setLookupError(null);
    setCandidate(null);
    setSubmitError(null);

    try {
      const found = await staffService.lookupStaffCandidate(canteenId, cleanEmail, { token });
      setCandidate(found);
    } catch (err) {
      console.error('[AssignStaffModal] Candidate lookup failed:', err);
      if (err.status === 404) {
        setLookupError(
          'No eligible staff found. Use an active staff or canteen admin account. Customer accounts must be set up as staff first.'
        );
      } else if (err.status === 403) {
        setLookupError('You do not have permission to find staff for this canteen.');
      } else {
        setLookupError(err.message || 'Failed to search candidate.');
      }
      setCandidate(null);
    } finally {
      setIsLookingUp(false);
    }
  };

  const handleEmailChange = (e) => {
    setEmailInput(e.target.value);
    // Invalidate previously found candidate if email is modified
    if (candidate) {
      setCandidate(null);
    }
    setLookupError(null);
    setSubmitError(null);
  };

  // Step 4: Submission
  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!candidate) {
      setSubmitError('Please search and verify an eligible staff candidate first.');
      return;
    }

    setIsSubmitting(true);
    setSubmitError(null);

    try {
      const payload = {
        user_id: candidate.user_id,
        counter_id: selectedCounterId ? parseInt(selectedCounterId, 10) : null,
        staff_role: selectedRole,
      };

      const newAssignment = await staffService.createStaffAssignment(canteenId, payload, { token });
      if (onSuccess) {
        onSuccess(newAssignment);
      }
      onClose();
    } catch (err) {
      console.error('[AssignStaffModal] Creation failed:', err);
      if (err.status === 409) {
        setSubmitError(
          `An active assignment already exists for this staff member with this scope (${
            selectedCounterId ? `Counter ${selectedCounterId}` : 'Entire canteen'
          }).`
        );
      } else if (err.status === 403) {
        setSubmitError('Permission denied: You are not authorized to create this assignment.');
      } else if (err.data && typeof err.data === 'object' && err.data.detail) {
        if (typeof err.data.detail === 'string') {
          setSubmitError(err.data.detail);
        } else if (Array.isArray(err.data.detail)) {
          setSubmitError(err.data.detail.map((d) => d.msg || JSON.stringify(d)).join(', '));
        } else {
          setSubmitError(JSON.stringify(err.data.detail));
        }
      } else {
        setSubmitError(err.message || 'Failed to create staff assignment.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const isSuperAdmin = currentUser?.role === 'SUPER_ADMIN';

  return (
    <ModalShell size="standard" onClose={onClose} disableDismiss={isSubmitting || isLookingUp} ariaLabelledBy="assign-staff-title">
        {/* Modal Header */}
        <div className="modal-header flex items-center justify-between pb-3 border-b mb-4">
          <div className="flex items-center gap-2">
            <AppIcon name="staff" size={20} />
            <h3 id="assign-staff-title" className="text-lg font-bold">
              Assign Staff
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="sqms-icon-button"
            disabled={isSubmitting || isLookingUp}
            aria-label="Close modal"
          >
            <AppIcon name="close" size={16} />
            ✕
          </button>
        </div>

        {submitError && (
          <div className="error-banner mb-4">
            <div className="error-title">Assignment Failed</div>
            <div className="error-message text-xs">{submitError}</div>
          </div>
        )}

        <form onSubmit={handleSubmit} className="modal-body assign-staff-form">
          <div className="assign-staff-email-field">
            <label className="form-label" htmlFor="candidate-email">
              Email <span className="text-danger">*</span>
            </label>
            <div className="assign-staff-email-row">
              <input
                id="candidate-email"
                ref={emailInputRef}
                type="email"
                className="form-input"
                placeholder="name@example.com"
                value={emailInput}
                onChange={handleEmailChange}
                disabled={isSubmitting || isLookingUp}
                required
              />
              <button
                type="button"
                onClick={handleLookup}
                disabled={isLookingUp || isSubmitting || !emailInput.trim()}
                className="btn btn-outline btn-sm shrink-0"
              >
                {isLookingUp ? 'Searching...' : 'Find User'}
              </button>
            </div>

            {lookupError && (
              <div className="text-xs text-danger mt-2 p-2 bg-danger/10 border border-danger/30 rounded">
                {lookupError}
              </div>
            )}

            {candidate && (
              <div className="candidate-card mt-3 p-3 bg-success/10 border border-success/30 rounded-lg flex items-center justify-between animate-fade-in">
                <div>
                  <div className="font-bold text-sm text-foreground flex items-center gap-2">
                    <span>{candidate.full_name}</span>
                    <span className="badge badge-subtle text-[10px] uppercase font-mono">
                      {candidate.global_role}
                    </span>
                  </div>
                  <div className="text-xs text-muted">
                    {candidate.email}
                  </div>
                </div>
                <span className="text-success text-xs font-semibold flex items-center gap-1">
                  <span>✓</span> Verified Candidate
                </span>
              </div>
            )}
          </div>

          <div className="form-group">
            <label className="form-label" htmlFor="assign-role">
              Role <span className="text-danger">*</span>
            </label>
            <select
              id="assign-role"
              className="form-select w-full text-sm"
              value={selectedRole}
              onChange={(e) => setSelectedRole(e.target.value)}
              disabled={isSubmitting || !candidate}
            >
              <option value="OPERATOR">Operator</option>
              <option value="CASHIER">Cashier</option>
              {isSuperAdmin && (
                <option value="MANAGER">Manager</option>
              )}
            </select>
            <span className="text-xs text-muted block mt-1">
              {!isSuperAdmin
                ? 'Canteen admins can assign operators and cashiers.'
                : 'You can also assign managers.'}
            </span>
          </div>

          <div className="form-group">
            <label className="form-label" htmlFor="assign-counter">
              Assignment Scope <span className="text-danger">*</span>
            </label>
            <select
              id="assign-counter"
              className="form-select w-full text-sm"
              value={selectedCounterId}
              onChange={(e) => setSelectedCounterId(e.target.value)}
              disabled={isSubmitting || !candidate}
            >
              <option value="">Entire canteen</option>
              {counters.map((ctr) => {
                const counterName = counterDisplayName(ctr);
                return (
                  <option key={ctr.id} value={ctr.id}>
                    Counter {ctr.counter_number}{counterName ? ` — ${counterName}` : ''} {!ctr.is_active ? '(Inactive)' : ''}
                  </option>
                );
              })}
            </select>
            <span className="text-xs text-muted block mt-1">
              Choose the entire canteen or one counter.
            </span>
          </div>

          {/* Modal Actions */}
          <div className="modal-actions flex justify-end gap-3">
            <button
              type="button"
              onClick={onClose}
              className="btn btn-outline btn-sm"
              disabled={isSubmitting || isLookingUp}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary btn-sm flex items-center gap-1"
              disabled={isSubmitting || !candidate}
            >
              {isSubmitting ? (
                <>
                  <span className="sqms-inline-spinner" aria-hidden="true" /> Assigning...
                </>
              ) : (
                'Assign Staff'
              )}
            </button>
          </div>
        </form>
    </ModalShell>
  );
}
