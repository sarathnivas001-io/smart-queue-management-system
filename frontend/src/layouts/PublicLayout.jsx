import React from 'react';
import { NavLink, Link, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { getRoleDefaultPath } from '../utils/authUtils.js';

export default function PublicLayout() {
  const { user, isAuthenticated, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate('/');
  };

  return (
    <div className="app-container">
      <header className="header">
        <div className="header-brand">
          <Link to="/" className="brand-link">
            <span className="header-logo">⚡</span>
            <span className="header-title">Smart Queue Management System</span>
          </Link>
        </div>

        <nav className="nav-links">
          <NavLink to="/" end className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
            Home
          </NavLink>
          <NavLink to="/health" className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
            Health Diagnostics
          </NavLink>
          {isAuthenticated && user && (
            <NavLink
              to={getRoleDefaultPath(user.role)}
              className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
            >
              My Portal ({user.role})
            </NavLink>
          )}
        </nav>

        <div className="header-actions">
          {isAuthenticated && user ? (
            <div className="header-user-info">
              <span className="header-user-name">
                Signed in as <strong>{user.full_name}</strong>
              </span>
              <button onClick={handleLogout} className="btn btn-outline btn-sm">
                Sign Out
              </button>
            </div>
          ) : (
            <>
              <Link to="/login" className="btn btn-outline">
                Sign In
              </Link>
              <Link to="/register" className="btn btn-primary">
                Register
              </Link>
            </>
          )}
        </div>
      </header>

      <main className="main-content">
        <Outlet />
      </main>

      <footer className="footer">
        <p>Smart Queue Management System (SQMS) &bull; React + Vite Frontend &bull; Milestone 9</p>
      </footer>
    </div>
  );
}
