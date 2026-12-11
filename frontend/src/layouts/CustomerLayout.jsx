import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { useCart } from '../hooks/useCart.js';
import DashboardShell from '../components/DashboardShell.jsx';

export default function CustomerLayout() {
  const { user, logout } = useAuth();
  const { totalItems } = useCart();
  const navigate = useNavigate();
  const handleLogout = () => { logout(); navigate('/login', { replace: true }); };
  const navigation = [
    { to: '/customer', label: 'Discover', end: true, icon: 'building' },
    { to: '/customer/cart', label: 'Your cart', badge: totalItems, icon: 'cart' },
    { to: '/customer/orders', label: 'Orders', icon: 'document' },
    { to: '/customer/queue', label: 'Live queue', icon: 'sessions' },
  ];

  return (
    <div className="sqms-customer-layout">
      <DashboardShell
        portal="customer"
        portalLabel="Order portal"
        user={user}
        onLogout={handleLogout}
        navigation={navigation}
        footerContent={<p>Order and token updates appear here.</p>}
      />
    </div>
  );
}
