import React, { useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import ThemeSwitcher from './ThemeSwitcher.jsx';
import AppIcon from './AppIcon.jsx';

const workspaceNames = {
  customer: 'Smart Queue',
  staff: 'Kitchen Workspace',
  admin: 'Canteen Management',
  'super-admin': 'Administration',
};

export default function DashboardShell({
  portal,
  portalLabel,
  user,
  onLogout,
  navigation,
  headerContent,
  sidebarContent,
  footerContent,
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const location = useLocation();
  const current = navigation.find(({ to, end }) =>
    end ? location.pathname === to : location.pathname === to || location.pathname.startsWith(`${to}/`),
  );
  const workspaceName = workspaceNames[portal] || 'Smart Queue';

  return (
    <div className={`sqms-dashboard sqms-dashboard-${portal}`}>
      <header className="sqms-topbar">
        <Link to="/" className="sqms-brand" aria-label={`${workspaceName} home`}>
          <span className="sqms-brand-mark" aria-hidden="true"><AppIcon name={portal === 'admin' ? 'overview' : portal === 'staff' ? 'staff' : 'menu'} size={19} /></span>
          <span className="sqms-brand-name">{workspaceName}</span>
        </Link>
        {portalLabel && portalLabel !== workspaceName && <span className="sqms-portal-label">{portalLabel}</span>}
        {portal === 'customer' && (
          <nav className="sqms-customer-desktop-nav" aria-label="Customer navigation">
            {navigation.map(({ to, label, end, badge }) => (
              <NavLink key={to} to={to} end={end}>
                {label}
                {badge > 0 && <span className="sqms-cart-count" aria-label={`${badge} items in cart`}>{badge}</span>}
              </NavLink>
            ))}
          </nav>
        )}
        <button
          type="button"
          className="sqms-sidebar-toggle"
          aria-expanded={!sidebarCollapsed}
          aria-controls="sqms-primary-navigation"
          aria-label={sidebarCollapsed ? 'Expand navigation' : 'Collapse navigation'}
          title={sidebarCollapsed ? 'Expand navigation' : 'Collapse navigation'}
          onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}
        >
          <AppIcon name={sidebarCollapsed ? 'panelExpand' : 'panelCollapse'} size={17} />
        </button>
        <button
          type="button"
          className="sqms-mobile-menu-button"
          aria-expanded={menuOpen}
          aria-controls="sqms-primary-navigation"
          onClick={() => setMenuOpen((open) => !open)}
        >
          <span aria-hidden="true">{menuOpen ? 'Close' : 'Menu'}</span>
        </button>
        {headerContent && <div className="sqms-header-content">{headerContent}</div>}
        <div className="sqms-topbar-actions">
          <ThemeSwitcher />
          {user && (
            <details className="sqms-account-menu">
              <summary aria-label={`Account menu for ${user.full_name}`}>
                <span className="sqms-avatar" aria-hidden="true">{user.full_name?.trim()?.charAt(0)?.toUpperCase() || 'U'}</span>
                <span className="sqms-account-name">{user.full_name}</span>
              </summary>
              <div className="sqms-account-popover">
                <span className="sqms-account-email">{user.email}</span>
                <button type="button" onClick={onLogout}>Sign out</button>
              </div>
            </details>
          )}
        </div>
      </header>

      <div className={`sqms-dashboard-frame${sidebarCollapsed ? ' is-sidebar-collapsed' : ''}`}>
        <aside id="sqms-primary-navigation" className={`sqms-sidebar${menuOpen ? ' is-open' : ''}${sidebarCollapsed ? ' is-collapsed' : ''}`}>
          <div className="sqms-sidebar-caption">Workspace</div>
          <nav aria-label={`${portalLabel} navigation`}>
            {navigation.map(({ to, label, end, icon, badge }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                onClick={() => setMenuOpen(false)}
                aria-label={label}
                title={sidebarCollapsed ? label : undefined}
                className={({ isActive }) => `sqms-nav-link${isActive ? ' is-active' : ''}`}
              >
                {icon && <span className="sqms-nav-icon"><AppIcon name={icon} /></span>}
                <span>{label}</span>
                {badge > 0 && <span className="sqms-cart-count" aria-label={`${badge} items in cart`}>{badge}</span>}
              </NavLink>
            ))}
          </nav>
          {sidebarContent && <div className="sqms-sidebar-extra">{sidebarContent}</div>}
          {footerContent && <div className="sqms-sidebar-footer">{footerContent}</div>}
        </aside>

        <main className="sqms-workspace" id="main-content">
          <div className="sqms-page-context" aria-label="Current page">
            <span>{portalLabel}</span>
            {current && <><span aria-hidden="true">/</span><span aria-current="page">{current.label}</span></>}
          </div>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
