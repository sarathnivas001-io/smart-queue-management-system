import React from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';

import { AuthProvider } from './context/AuthContext.jsx';
import { CartProvider } from './context/CartContext.jsx';
import ProtectedRoute from './components/ProtectedRoute.jsx';
import GuestRoute from './components/GuestRoute.jsx';
import { USER_ROLES } from './utils/authUtils.js';

import PublicLayout from './layouts/PublicLayout.jsx';
import CustomerLayout from './layouts/CustomerLayout.jsx';
import StaffLayout from './layouts/StaffLayout.jsx';
import AdminLayout from './layouts/AdminLayout.jsx';
import SuperAdminLayout from './layouts/SuperAdminLayout.jsx';

import Home from './pages/Home.jsx';
import Login from './pages/Login.jsx';
import Register from './pages/Register.jsx';
import HealthCheck from './pages/HealthCheck.jsx';
import NotFound from './pages/NotFound.jsx';

import CustomerHome from './pages/customer/CustomerHome.jsx';
import CanteenDetail from './pages/customer/CanteenDetail.jsx';
import MenuBrowse from './pages/customer/MenuBrowse.jsx';
import MenuItemDetail from './pages/customer/MenuItemDetail.jsx';
import Cart from './pages/customer/Cart.jsx';
import OrderConfirmation from './pages/customer/OrderConfirmation.jsx';
import OrderHistory from './pages/customer/OrderHistory.jsx';
import OrderTracking from './pages/customer/OrderTracking.jsx';

import StaffQueue from './pages/staff/StaffQueue.jsx';
import StaffOrders from './pages/staff/StaffOrders.jsx';
import AdminHome from './pages/admin/AdminHome.jsx';
import CanteenOverview from './pages/admin/CanteenOverview.jsx';
import CounterManagement from './pages/admin/CounterManagement.jsx';
import StaffManagement from './pages/admin/StaffManagement.jsx';
import CategoryManagement from './pages/admin/CategoryManagement.jsx';
import MenuManagement from './pages/admin/MenuManagement.jsx';
import SessionManagement from './pages/admin/SessionManagement.jsx';
import AdminPlaceholder from './pages/admin/AdminPlaceholder.jsx';
import SuperAdminHome from './pages/super-admin/SuperAdminHome.jsx';
import SuperAdminCanteens from './pages/super-admin/SuperAdminCanteens.jsx';
import SuperAdminCanteenAdmins from './pages/super-admin/SuperAdminCanteenAdmins.jsx';
import SuperAdminUsers from './pages/super-admin/SuperAdminUsers.jsx';

export default function App() {
  return (
    <AuthProvider>
      <CartProvider>
        <BrowserRouter>
          <Routes>
            {/* Public Application Routes */}
            <Route path="/" element={<PublicLayout />}>
              <Route index element={<Home />} />
              <Route
                path="login"
                element={
                  <GuestRoute>
                    <Login />
                  </GuestRoute>
                }
              />
              <Route
                path="register"
                element={
                  <GuestRoute>
                    <Register />
                  </GuestRoute>
                }
              />
              <Route path="health" element={<HealthCheck />} />
            </Route>

            {/* Customer Portal (Protected - CUSTOMER Role Only) */}
            <Route
              path="/customer"
              element={
                <ProtectedRoute allowedRoles={[USER_ROLES.CUSTOMER]}>
                  <CustomerLayout />
                </ProtectedRoute>
              }
            >
              <Route index element={<CustomerHome />} />
              <Route path="cart" element={<Cart />} />
              <Route
                path="orders/:orderId/confirmation"
                element={<OrderConfirmation />}
              />
              <Route path="canteens/:canteenId" element={<CanteenDetail />} />
              <Route
                path="canteens/:canteenId/counters/:counterId/menu"
                element={<MenuBrowse />}
              />
              <Route
                path="canteens/:canteenId/counters/:counterId/menu/items/:itemId"
                element={<MenuItemDetail />}
              />
              <Route path="orders" element={<OrderHistory />} />
              <Route path="orders/:orderId" element={<OrderTracking />} />
              <Route path="queue" element={<CustomerHome />} />
              <Route path="*" element={<CustomerHome />} />
            </Route>

            {/* Staff Portal (Protected - STAFF, CANTEEN_ADMIN, SUPER_ADMIN Roles) */}
            <Route
              path="/staff"
              element={
                <ProtectedRoute
                  allowedRoles={[
                    USER_ROLES.STAFF,
                    USER_ROLES.CANTEEN_ADMIN,
                    USER_ROLES.SUPER_ADMIN,
                  ]}
                >
                  <StaffLayout />
                </ProtectedRoute>
              }
            >
              <Route index element={<StaffQueue />} />
              <Route path="queue" element={<StaffQueue />} />
              <Route path="orders" element={<StaffOrders />} />
              <Route path="*" element={<StaffQueue />} />
            </Route>

            {/* Canteen Admin Portal (Protected - CANTEEN_ADMIN Role Only) */}
            <Route
              path="/admin"
              element={
                <ProtectedRoute allowedRoles={[USER_ROLES.CANTEEN_ADMIN]}>
                  <AdminLayout />
                </ProtectedRoute>
              }
            >
              <Route index element={<AdminHome />} />
              <Route path="canteens/:canteenId/overview" element={<CanteenOverview />} />
              <Route path="canteens/:canteenId/counters" element={<CounterManagement />} />
              <Route path="canteens/:canteenId/staff" element={<StaffManagement />} />
              <Route path="canteens/:canteenId/categories" element={<CategoryManagement />} />
              <Route path="canteens/:canteenId/menu" element={<MenuManagement />} />
              <Route path="canteens/:canteenId/sessions" element={<SessionManagement />} />
              <Route path="*" element={<AdminHome />} />
            </Route>

            {/* Super Admin Console (Protected - SUPER_ADMIN Role Only) */}
            <Route
              path="/super-admin"
              element={
                <ProtectedRoute allowedRoles={[USER_ROLES.SUPER_ADMIN]}>
                  <SuperAdminLayout />
                </ProtectedRoute>
              }
            >
              <Route index element={<SuperAdminHome />} />
              <Route path="canteens" element={<SuperAdminCanteens />} />
              <Route path="canteens/:canteenId/administrators" element={<SuperAdminCanteenAdmins />} />
              <Route path="users" element={<SuperAdminUsers />} />
              <Route path="*" element={<SuperAdminHome />} />
            </Route>

            {/* Catch-all Not Found Route */}
            <Route path="*" element={<NotFound />} />
          </Routes>
        </BrowserRouter>
      </CartProvider>
    </AuthProvider>
  );
}
