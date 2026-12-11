import React, { Suspense, lazy } from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';

import { AuthProvider } from './context/AuthContext.jsx';
import { CartProvider } from './context/CartContext.jsx';
import { ThemeProvider } from './context/ThemeContext.jsx';
import ProtectedRoute from './components/ProtectedRoute.jsx';
import GuestRoute from './components/GuestRoute.jsx';
import { USER_ROLES } from './utils/authUtils.js';

const PublicLayout = lazy(() => import('./layouts/PublicLayout.jsx'));
const CustomerLayout = lazy(() => import('./layouts/CustomerLayout.jsx'));
const StaffLayout = lazy(() => import('./layouts/StaffLayout.jsx'));
const AdminLayout = lazy(() => import('./layouts/AdminLayout.jsx'));
const SuperAdminLayout = lazy(() => import('./layouts/SuperAdminLayout.jsx'));

const Home = lazy(() => import('./pages/Home.jsx'));
const Login = lazy(() => import('./pages/Login.jsx'));
const Register = lazy(() => import('./pages/Register.jsx'));
const HealthCheck = lazy(() => import('./pages/HealthCheck.jsx'));
const NotFound = lazy(() => import('./pages/NotFound.jsx'));

const CustomerHome = lazy(() => import('./pages/customer/CustomerHome.jsx'));
const CanteenDetail = lazy(() => import('./pages/customer/CanteenDetail.jsx'));
const MenuBrowse = lazy(() => import('./pages/customer/MenuBrowse.jsx'));
const MenuItemDetail = lazy(() => import('./pages/customer/MenuItemDetail.jsx'));
const Cart = lazy(() => import('./pages/customer/Cart.jsx'));
const OrderConfirmation = lazy(() => import('./pages/customer/OrderConfirmation.jsx'));
const OrderHistory = lazy(() => import('./pages/customer/OrderHistory.jsx'));
const OrderTracking = lazy(() => import('./pages/customer/OrderTracking.jsx'));

const StaffQueue = lazy(() => import('./pages/staff/StaffQueue.jsx'));
const StaffOrders = lazy(() => import('./pages/staff/StaffOrders.jsx'));
const AdminHome = lazy(() => import('./pages/admin/AdminHome.jsx'));
const CanteenOverview = lazy(() => import('./pages/admin/CanteenOverview.jsx'));
const CounterManagement = lazy(() => import('./pages/admin/CounterManagement.jsx'));
const StaffManagement = lazy(() => import('./pages/admin/StaffManagement.jsx'));
const CategoryManagement = lazy(() => import('./pages/admin/CategoryManagement.jsx'));
const MenuManagement = lazy(() => import('./pages/admin/MenuManagement.jsx'));
const SessionManagement = lazy(() => import('./pages/admin/SessionManagement.jsx'));
const SuperAdminHome = lazy(() => import('./pages/super-admin/SuperAdminHome.jsx'));
const SuperAdminCanteens = lazy(() => import('./pages/super-admin/SuperAdminCanteens.jsx'));
const SuperAdminCanteenAdmins = lazy(() => import('./pages/super-admin/SuperAdminCanteenAdmins.jsx'));
const SuperAdminUsers = lazy(() => import('./pages/super-admin/SuperAdminUsers.jsx'));

export default function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <CartProvider>
          <BrowserRouter>
            <Suspense fallback={<div role="status" aria-live="polite">Loading page…</div>}>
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
            </Suspense>
          </BrowserRouter>
        </CartProvider>
      </AuthProvider>
    </ThemeProvider>
  );
}
