/**
 * Admin Home Entry & Routing Coordinator.
 *
 * Implements Stage 9.10.2 Task 4:
 * 1. Discovers user's permitted managed canteens.
 * 2. Restores last authorized selection from sessionStorage (user-scoped key).
 * 3. Falls back to first authorized canteen default.
 * 4. Navigates cleanly to /admin/canteens/:canteenId/overview.
 * 5. Displays an informative empty state if the user has no assigned canteens.
 */

import React, { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { useAdmin } from '../../context/AdminContext.jsx';

export default function AdminHome() {
  const { user } = useAuth();
  const {
    canteens,
    isLoadingCanteens,
    error,
    refreshCanteens,
    selectCanteen,
  } = useAdmin();
  const navigate = useNavigate();

  useEffect(() => {
    if (isLoadingCanteens) return;

    if (canteens && canteens.length > 0) {
      const storageKey = user?.id ? `sqms_admin_canteen_id_${user.id}` : null;
      const storedId = storageKey ? sessionStorage.getItem(storageKey) : null;

      // Find matching authorized canteen or fallback to the first one
      const match = canteens.find((c) => String(c.id) === String(storedId));
      const targetCanteen = match || canteens[0];

      selectCanteen(targetCanteen.id, false);
      navigate(`/admin/canteens/${targetCanteen.id}/overview`, { replace: true });
    }
  }, [canteens, isLoadingCanteens, user, selectCanteen, navigate]);

  if (isLoadingCanteens) {
    return (
      <div className="portal-content">
        <div className="loading-state">
          <div className="loading-spinner"></div>
          <p className="loading-text">Discovering authorized managed canteens...</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="portal-content">
        <div className="error-banner">
          <div className="error-title">Unable to Load Managed Canteens</div>
          <div className="error-message">{error}</div>
          <button onClick={refreshCanteens} className="btn btn-secondary btn-sm mt-3">
            Retry Canteen Discovery
          </button>
        </div>
      </div>
    );
  }

  // Meaningful empty state when administrator has no assigned canteens
  return (
    <div className="portal-content">
      <div className="empty-state-card text-center p-8">
        <div className="empty-icon text-4xl mb-4">🏪</div>
        <h3 className="empty-title text-xl font-bold mb-2">No Managed Canteens Assigned</h3>
        <p className="empty-desc text-muted max-w-md mx-auto mb-6">
          Your account ({user?.email}) currently does not hold an active staff assignment for any food canteen.
          To manage a canteen, a Super Administrator must first assign you as a Manager.
        </p>
        <div className="empty-actions flex justify-center gap-3">
          <button onClick={refreshCanteens} className="btn btn-primary btn-sm">
            Refresh Assignment Status
          </button>
        </div>
      </div>
    </div>
  );
}
