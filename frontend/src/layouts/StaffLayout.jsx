import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { StaffProvider } from '../context/StaffContext.jsx';
import DashboardShell from '../components/DashboardShell.jsx';

function StaffWorkspace() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  return (
    <DashboardShell
      portal="staff"
      portalLabel="Staff operations"
      user={user}
      onLogout={() => { logout(); navigate('/login', { replace: true }); }}
      navigation={[
        { to: '/staff/queue', label: 'Serving queue', icon: 'sessions' },
        { to: '/staff/orders', label: 'Kitchen orders', icon: 'menu' },
      ]}
      footerContent={<p>Queue updates appear here.</p>}
    />
  );
}

export default function StaffLayout() {
  return <StaffProvider><StaffWorkspace /></StaffProvider>;
}
