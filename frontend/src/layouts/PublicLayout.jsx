import React from 'react';
import { NavLink, Link, Outlet, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { getRoleDefaultPath } from '../utils/authUtils.js';
import ThemeSwitcher from '../components/ThemeSwitcher.jsx';
import AppIcon from '../components/AppIcon.jsx';

export default function PublicLayout() {
  const { user, isAuthenticated, logout } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const isLandingPage = pathname === '/';
  const isAuthPage = pathname === '/login' || pathname === '/register';
  const handleLogout = () => { logout(); navigate('/'); };

  return (
    <div className={`app-container sqms-public-app${isLandingPage ? ' sqms-landing-app' : ''}${isAuthPage ? ' sqms-auth-route' : ''}`}>
      <a className="sqms-skip-link" href="#main-content">Skip to content</a>
      {!isLandingPage && <header className="sqms-public-header">
        <Link to="/" className="sqms-brand" aria-label="Smart Queue home">
          <span className="sqms-brand-mark" aria-hidden="true"><AppIcon name="menu" size={19} /></span>
          <span className="sqms-brand-name">Smart Queue</span>
        </Link>
        {!isAuthPage && <nav className="sqms-public-nav" aria-label="Main navigation">
          <NavLink to="/" end>Home</NavLink>
          <Link to="/#features">Features</Link>
          <Link to="/#how-it-works">How it works</Link>
          <NavLink to="/health">Service status</NavLink>
          {isAuthenticated && user && <Link to={getRoleDefaultPath(user.role)}>My portal</Link>}
        </nav>}
        <div className="sqms-public-actions">
          <ThemeSwitcher />
          {!isAuthPage && (isAuthenticated && user ? (
            <>
              <span className="sqms-public-user">{user.full_name}</span>
              <button className="sqms-button sqms-button-secondary" onClick={handleLogout}>Sign out</button>
            </>
          ) : (
            <>
              <Link className="sqms-button sqms-button-secondary" to="/login">Sign in</Link>
              <Link className="sqms-button sqms-button-primary" to="/register">Create account</Link>
            </>
          ))}
        </div>
      </header>}
      <main className={`main-content sqms-public-main${isAuthPage ? ' sqms-auth-main' : ''}`} id="main-content"><Outlet /></main>
      {!isAuthPage && <footer className="sqms-public-footer">
        <div className="sqms-footer-brand">
          <p>{isLandingPage ? 'Campus dining, made simple.' : 'Campus ordering, made simple.'}</p>
          <small>© {new Date().getFullYear()}{isLandingPage ? ' Smart Queue' : ''}</small>
        </div>
        <nav className="sqms-footer-links" aria-label="Footer navigation">
          <Link to="/#features">Features</Link>
          <Link to="/#how-it-works">How it works</Link>
          {!isLandingPage && <><Link to="/login">Sign in</Link><Link to="/register">Register</Link></>}
        </nav>
      </footer>}
    </div>
  );
}
