import React from 'react';
import { Link } from 'react-router-dom';

export default function SuperAdminHome() {
  return (
    <div className="portal-content">
      <div className="portal-content-header">
        <h2 className="portal-content-title">Super Administrator Console</h2>
        <p className="portal-content-subtitle">
          System-wide governance, cross-canteen analytics, and global user permissions.
        </p>
      </div>

      <div className="portal-cards-grid">
        <div className="portal-card-box">
          <h3 className="card-box-title">Global Canteens</h3>
          <p className="card-box-desc">All registered canteen facilities across the network.</p>
          <span className="status-pill connected">Multi-Facility Ready</span>
        </div>

        <div className="portal-card-box">
          <h3 className="card-box-title">Role Governance</h3>
          <p className="card-box-desc">Manage RBAC roles: Super Admin, Canteen Admin, Staff, Customer.</p>
          <span className="status-pill healthy">RBAC Enforced</span>
        </div>

        <div className="portal-card-box">
          <h3 className="card-box-title">Platform Health</h3>
          <p className="card-box-desc">Real-time health telemetry across PostgreSQL and Redis.</p>
          <Link to="/health" className="btn btn-subtle btn-sm">
            View Live Health
          </Link>
        </div>
      </div>
    </div>
  );
}
