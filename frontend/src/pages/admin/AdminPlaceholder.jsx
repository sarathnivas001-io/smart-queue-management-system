/**
 * Clearly Labeled Placeholder Component for Upcoming Admin Substages.
 *
 * Requirements (Task 3):
 * - Clearly indicates upcoming substage and planned functionality.
 * - Does not misleadingly present placeholders as completed functionality.
 */

import React from 'react';
import { Link, useParams } from 'react-router-dom';

export default function AdminPlaceholder({ title, stage, description, icon = '🚧' }) {
  const { canteenId } = useParams();
  const overviewUrl = canteenId ? `/admin/canteens/${canteenId}/overview` : '/admin';

  return (
    <div className="portal-content">
      <div className="empty-state-card text-center p-8 bg-surface border rounded-xl max-w-lg mx-auto">
        <div className="text-4xl mb-3">{icon}</div>
        <div className="badge badge-warning text-xs font-semibold mb-2">
          Scheduled for {stage}
        </div>
        <h3 className="text-xl font-bold mb-2">{title}</h3>
        <p className="text-sm text-muted mb-6">{description}</p>
        <Link to={overviewUrl} className="btn btn-outline btn-sm">
          &larr; Return to Canteen Overview
        </Link>
      </div>
    </div>
  );
}
