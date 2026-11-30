import React from 'react';
import { NavLink, Link, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { StaffProvider } from '../context/StaffContext.jsx';

export default function StaffLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <StaffProvider>
      <div className="app-container portal-layout staff-portal">
        <header className="portal-header">
          <div className="portal-brand">
            <Link to="/" className="brand-link">
              <span className="header-logo">⚡</span>
              <span className="header-title">SQMS</span>
            </Link>
            <span className="portal-badge badge-staff">Staff Portal</span>
          </div>

          <nav className="portal-nav">
            <NavLink
              to="/staff/queue"
              className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}
            >
              Queue Dashboard
            </NavLink>
            <NavLink
              to="/staff/orders"
              className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}
            >
              Kitchen Orders
            </NavLink>
          </nav>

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
            <div className="sidebar-section">
              <h4 className="sidebar-heading">Counter Operations</h4>
              <ul className="sidebar-links">
                <li>
                  <NavLink
                    to="/staff/queue"
                    className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
                  >
                    Serving Queue
                  </NavLink>
                </li>
                <li>
                  <NavLink
                    to="/staff/orders"
                    className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
                  >
                    Order Fulfillment
                  </NavLink>
                </li>
              </ul>
            </div>
            <div className="sidebar-info-box">
              <p className="text-xs text-muted">
                Staff live console active. Queue and kitchen order events are synced in real-time
                via WebSocket.
              </p>
            </div>
          </aside>

          <main className="portal-main">
            <Outlet />
          </main>
        </div>
      </div>
    </StaffProvider>
  );
}
