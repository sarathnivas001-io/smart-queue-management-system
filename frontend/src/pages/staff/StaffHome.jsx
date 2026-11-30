import React from 'react';
import { Link } from 'react-router-dom';

export default function StaffHome() {
  return (
    <div className="portal-content">
      <div className="portal-content-header">
        <h2 className="portal-content-title">Staff Counter Operations</h2>
        <p className="portal-content-subtitle">
          Manage live counter queues, advance tokens, and complete customer orders.
        </p>
      </div>

      <div className="portal-cards-grid">
        <div className="portal-card-box">
          <h3 className="card-box-title">Serving Counter</h3>
          <p className="card-box-desc">Currently assigned counter session details.</p>
          <span className="status-pill checking">Session Ready</span>
        </div>

        <div className="portal-card-box">
          <h3 className="card-box-title">Serving Token</h3>
          <p className="card-box-desc">Current serving token and waiting queue count.</p>
          <div className="token-display">
            <span className="token-number">--</span>
            <span className="token-label">Waiting: 0</span>
          </div>
        </div>

        <div className="portal-card-box">
          <h3 className="card-box-title">Next Customer</h3>
          <p className="card-box-desc">Advance serving queue to next token.</p>
          <button className="btn btn-primary btn-sm" disabled>
            Advance Queue &rarr;
          </button>
        </div>
      </div>
    </div>
  );
}
