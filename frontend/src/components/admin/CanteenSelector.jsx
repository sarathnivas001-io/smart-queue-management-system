/**
 * Reusable Canteen Selector Component for Admin Portal.
 *
 * Allows switching between authorized managed canteens.
 * Triggers state reset, details fetch, and route navigation via AdminContext.
 */

import React from 'react';
import { useAdmin } from '../../context/AdminContext.jsx';
import AppIcon from '../AppIcon.jsx';

export default function CanteenSelector() {
  const {
    canteens,
    selectedCanteenId,
    selectCanteen,
    isLoadingCanteens,
  } = useAdmin();

  if (isLoadingCanteens) {
    return (
      <div className="canteen-selector-loading">
        <span className="selector-spinner"></span>
        <span className="text-xs text-muted">Loading canteens...</span>
      </div>
    );
  }

  if (!canteens || canteens.length === 0) {
    return (
      <div className="canteen-selector-empty">
        <span className="badge badge-warning text-xs">No Canteens Assigned</span>
      </div>
    );
  }

  const handleChange = (e) => {
    const newId = e.target.value;
    if (newId) {
      selectCanteen(newId, true);
    }
  };

  return (
    <div className="canteen-selector-wrapper">
      <label htmlFor="admin-canteen-select" className="canteen-selector-label">
        <AppIcon name="building" size={16} className="selector-icon" /> Canteen:
      </label>
      <select
        id="admin-canteen-select"
        className="form-select canteen-select-input"
        value={selectedCanteenId || ''}
        onChange={handleChange}
      >
        {canteens.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name} ({c.code}) {!c.is_active ? '— [Inactive]' : ''}
          </option>
        ))}
      </select>
    </div>
  );
}
