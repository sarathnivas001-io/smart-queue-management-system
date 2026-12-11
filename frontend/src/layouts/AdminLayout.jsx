import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { AdminProvider, useAdmin } from '../context/AdminContext.jsx';
import CanteenSelector from '../components/admin/CanteenSelector.jsx';
import DashboardShell from '../components/DashboardShell.jsx';

function AdminWorkspace() {
  const { user, logout } = useAuth();
  const { selectedCanteenId, selectedCanteen, canManageCanteen } = useAdmin();
  const navigate = useNavigate();
  const base = selectedCanteenId ? `/admin/canteens/${selectedCanteenId}` : '/admin';
  return (
    <DashboardShell
      portal="admin"
      portalLabel="Canteen Management"
      user={user}
      onLogout={() => { logout(); navigate('/login', { replace: true }); }}
      headerContent={<CanteenSelector />}
      navigation={selectedCanteenId ? [
        { to: `${base}/overview`, label: 'Overview', icon: 'overview' },
        { to: `${base}/counters`, label: 'Counters', icon: 'counter' },
        { to: `${base}/staff`, label: 'Staff', icon: 'staff' },
        { to: `${base}/categories`, label: 'Categories', icon: 'categories' },
        { to: `${base}/menu`, label: 'Menu items', icon: 'menu' },
        { to: `${base}/sessions`, label: 'Service sessions', icon: 'sessions' },
      ] : [{ to: '/admin', label: 'Overview', end: true, icon: 'overview' }]}
      sidebarContent={selectedCanteen && (
        <div className="sqms-workspace-card">
          <span className="sqms-sidebar-caption">Current canteen</span>
          <strong>{selectedCanteen.name}</strong>
          <span className={`sqms-status ${selectedCanteen.is_active ? 'is-active' : 'is-inactive'}`}>
            {selectedCanteen.is_active ? 'Active' : 'Deactivated'} · {canManageCanteen ? 'Manager' : 'Operator'}
          </span>
        </div>
      )}
      footerContent={<p>Managing your assigned canteen.</p>}
    />
  );
}

export default function AdminLayout() {
  return <AdminProvider><AdminWorkspace /></AdminProvider>;
}
