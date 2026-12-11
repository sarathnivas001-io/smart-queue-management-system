import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import DashboardShell from '../components/DashboardShell.jsx';

export default function SuperAdminLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  return (
    <DashboardShell
      portal="super-admin"
      portalLabel="Global administration"
      user={user}
      onLogout={() => { logout(); navigate('/login', { replace: true }); }}
      navigation={[
        { to: '/super-admin', label: 'Overview', end: true, icon: 'overview' },
        { to: '/super-admin/canteens', label: 'Canteens', icon: 'building' },
        { to: '/super-admin/users', label: 'Global users', icon: 'staff' },
      ]}
      footerContent={<p>Changes are recorded for review.</p>}
    />
  );
}
