import React from 'react';
import { NavLink, Link, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';

export default function SuperAdminLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <div className="app-container portal-layout super-admin-portal">
      <header className="portal-header">
        <div className="portal-brand">
          <Link to="/" className="brand-link">
            <span className="header-logo">⚡</span>
            <span className="header-title">SQMS</span>
          </Link>
          <span className="portal-badge badge-super">Super Admin</span>
        </div>

        <nav className="portal-nav">
          <NavLink to="/super-admin" end className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}>
            System Console
          </NavLink>
          <NavLink to="/super-admin/canteens" className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}>
            All Canteens
          </NavLink>
          <NavLink to="/super-admin/users" className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}>
            Global Users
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
            <h4 className="sidebar-heading">Global Administration</h4>
            <ul className="sidebar-links">
              <li>
                <NavLink to="/super-admin" end className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
                  Overview
                </NavLink>
              </li>
              <li>
                <NavLink to="/super-admin/canteens" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
                  Canteens & Counters
                </NavLink>
              </li>
              <li>
                <NavLink to="/super-admin/users" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
                  User Access
                </NavLink>
              </li>
            </ul>
          </div>
        </aside>

        <main className="portal-main">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
