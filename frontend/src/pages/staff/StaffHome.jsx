import React from 'react';
import { Link } from 'react-router-dom';

export default function StaffHome() {
  return (
    <div className="portal-content sqms-ops-page sqms-staff-page">
      <div className="portal-content-header">
        <h2 className="portal-content-title">Staff workspace</h2>
        <p className="portal-content-subtitle">
          Manage queues and orders.
        </p>
      </div>

      <div className="portal-cards-grid">
        <div className="portal-card-box">
          <h3 className="card-box-title">Serving Counter</h3>
          <span className="status-pill checking">Ready</span>
        </div>

        <div className="portal-card-box">
          <h3 className="card-box-title">Now serving</h3>
          <div className="token-display">
            <span className="token-number">--</span>
            <span className="token-label">Waiting: 0</span>
          </div>
        </div>

        <div className="portal-card-box">
          <h3 className="card-box-title">Next Customer</h3>
          <button className="btn btn-primary btn-sm" disabled>
            Serve next
          </button>
        </div>
      </div>
    </div>
  );
}
