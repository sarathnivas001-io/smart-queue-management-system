import React from 'react';
import { NavLink, Link, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { AdminProvider, useAdmin } from '../context/AdminContext.jsx';
import CanteenSelector from '../components/admin/CanteenSelector.jsx';

function AdminLayoutContent() {
  const { user, logout } = useAuth();
  const { selectedCanteenId, selectedCanteen, canManageCanteen } = useAdmin();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  const canteenBase = selectedCanteenId ? `/admin/canteens/${selectedCanteenId}` : '/admin';

  return (
    <div className="app-container portal-layout admin-portal">
      <header className="portal-header">
        <div className="portal-brand">
          <Link to="/" className="brand-link">
            <span className="header-logo">⚡</span>
            <span className="header-title">SQMS</span>
          </Link>
          <span className="portal-badge badge-admin">Canteen Admin</span>
        </div>

        {/* Global Canteen Selector in Header */}
        <div className="portal-header-center">
          <CanteenSelector />
        </div>

        <div className="portal-user-actions">
          {user && (
            <div className="portal-user-badge">
              <span className="user-name">{user.full_name}</span>
              <span className="user-email text-xs text-muted">{user.email}</span>
            </div>
          )}
          <button onClick={handleLogout} className="btn btn-outline btn-sm">
            Sign Out
          </button>
          <Link to="/" className="btn btn-subtle btn-sm">
            &larr; Public Home
          </Link>
        </div>
      </header>

      <div className="portal-body">
        <aside className="portal-sidebar">
          {selectedCanteen && (
            <div className="sidebar-canteen-summary">
              <h4 className="sidebar-canteen-name">{selectedCanteen.name}</h4>
              <div className="sidebar-canteen-badges">
                <span className={`status-pill text-xs ${selectedCanteen.is_active ? 'connected' : 'error'}`}>
                  {selectedCanteen.is_active ? 'Active' : 'Deactivated'}
                </span>
                <span className={`badge text-xs ${canManageCanteen ? 'badge-operator' : 'badge-cashier'}`}>
                  {canManageCanteen ? 'Role: Manager' : 'Role: Non-Manager'}
                </span>
              </div>
            </div>
          )}

          <div className="sidebar-section">
            <h4 className="sidebar-heading">Navigation</h4>
            <ul className="sidebar-links">
              <li>
                <NavLink
                  to={`${canteenBase}/overview`}
                  className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
                >
                  <span className="nav-icon">📊</span>
                  <span className="nav-label">Overview</span>
                </NavLink>
              </li>
              <li>
                <NavLink
                  to={`${canteenBase}/counters`}
                  className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
                >
                  <span className="nav-icon">🔢</span>
                  <span className="nav-label">Counters</span>
                  <span className="nav-tag text-xs text-muted">(9.10.3)</span>
                </NavLink>
              </li>
              <li>
                <NavLink
                  to={`${canteenBase}/staff`}
                  className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
                >
                  <span className="nav-icon">👥</span>
                  <span className="nav-label">Staff Assignments</span>
                  <span className="nav-tag text-xs text-muted">(9.10.4)</span>
                </NavLink>
              </li>
              <li>
                <NavLink
                  to={`${canteenBase}/categories`}
                  className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
                >
                  <span className="nav-icon">📁</span>
                  <span className="nav-label">Categories</span>
                  <span className="nav-tag text-xs text-muted">(9.10.5)</span>
                </NavLink>
              </li>
              <li>
                <NavLink
                  to={`${canteenBase}/menu`}
                  className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
                >
                  <span className="nav-icon">🍔</span>
                  <span className="nav-label">Menu Items</span>
                  <span className="nav-tag text-xs text-muted">(9.10.5)</span>
                </NavLink>
              </li>
              <li>
                <NavLink
                  to={`${canteenBase}/sessions`}
                  className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
                >
                  <span className="nav-icon">⏱️</span>
                  <span className="nav-label">Service Sessions</span>
                  <span className="nav-tag text-xs text-muted">(9.10.6)</span>
                </NavLink>
              </li>
            </ul>
          </div>

          <div className="sidebar-info-box">
            <p className="text-xs text-muted">
              Canteen administrative dashboard. Operational mutations strictly require active MANAGER role.
            </p>
          </div>
        </aside>

        <main className="portal-main">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

export default function AdminLayout() {
  return (
    <AdminProvider>
      <AdminLayoutContent />
    </AdminProvider>
  );
}
