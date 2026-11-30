import React from 'react';
import { NavLink, Link, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { useCart } from '../hooks/useCart.js';

export default function CustomerLayout() {
  const { user, logout } = useAuth();
  const { totalItems } = useCart();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <div className="app-container portal-layout customer-portal">
      <header className="portal-header">
        <div className="portal-brand">
          <Link to="/" className="brand-link">
            <span className="header-logo">⚡</span>
            <span className="header-title">SQMS</span>
          </Link>
          <span className="portal-badge badge-customer">Customer Portal</span>
        </div>

        <nav className="portal-nav">
          <NavLink to="/customer" end className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}>
            Dashboard
          </NavLink>
          <NavLink to="/customer/cart" className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}>
            🛒 Cart {totalItems > 0 && <span className="cart-badge-count">{totalItems}</span>}
          </NavLink>
          <NavLink to="/customer/orders" className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}>
            My Orders
          </NavLink>
          <NavLink to="/customer/queue" className={({ isActive }) => `portal-nav-item ${isActive ? 'active' : ''}`}>
            Live Queue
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
            <h4 className="sidebar-heading">Customer Area</h4>
            <ul className="sidebar-links">
              <li>
                <NavLink to="/customer" end className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
                  Overview
                </NavLink>
              </li>
              <li>
                <NavLink to="/customer/cart" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
                  Active Cart {totalItems > 0 && <span className="cart-badge-count">{totalItems}</span>}
                </NavLink>
              </li>
              <li>
                <NavLink to="/customer/orders" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
                  Order History
                </NavLink>
              </li>
              <li>
                <NavLink to="/customer/queue" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
                  Queue Status
                </NavLink>
              </li>
            </ul>
          </div>
          <div className="sidebar-info-box">
            <p className="text-xs text-muted">
              Logged in as customer. Active tokens and notifications will be managed here.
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
