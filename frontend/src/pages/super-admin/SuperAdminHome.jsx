import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { superAdminService } from '../../services/superAdminService.js';

const POLL_OPTIONS = [
  { value: '0', label: 'Off' },
  { value: '30', label: 'Every 30 seconds' },
  { value: '60', label: 'Every minute' },
  { value: '120', label: 'Every 2 minutes' },
];
const WINDOWS = [
  { value: '24h', label: 'Last 24 hours' },
  { value: '7d', label: 'Last 7 days' },
  { value: '30d', label: 'Last 30 days' },
  { value: 'all', label: 'All time' },
];
const ROLE_LABELS = {
  CUSTOMER: 'Customers',
  STAFF: 'Staff',
  CANTEEN_ADMIN: 'Canteen administrators',
  SUPER_ADMIN: 'Super administrators',
};
const ORDER_STATUSES = ['PENDING', 'PLACED', 'IN_PREPARATION', 'READY_FOR_PICKUP', 'COMPLETED', 'CANCELLED'];

function MetricCard({ title, total, active, inactive }) {
  return (
    <section className="portal-card-box metric-card" aria-label={`${title} metrics`}>
      <h3 className="card-box-title">{title}</h3>
      <p className="metric-value text-3xl font-extrabold">{total}</p>
      <p className="metric-subtext text-xs text-muted">{active} active · {inactive} inactive</p>
    </section>
  );
}

export default function SuperAdminHome() {
  const { token } = useAuth();
  const [period, setPeriod] = useState('30d');
  const [pollSeconds, setPollSeconds] = useState('0');
  const [dashboard, setDashboard] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const inFlight = useRef(false);
  const hasLoaded = useRef(false);

  const refresh = useCallback(async ({ quiet = false } = {}) => {
    if (!token || inFlight.current) return;
    inFlight.current = true;
    if (!quiet && !hasLoaded.current) setLoading(true);
    try {
      const next = await superAdminService.getDashboard(period, token);
      setDashboard(next);
      setError('');
    } catch (err) {
      setError(err.message || 'Unable to load system metrics.');
    } finally {
      inFlight.current = false;
      hasLoaded.current = true;
      setLoading(false);
    }
  }, [period, token]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    const seconds = Number(pollSeconds);
    if (!seconds) return undefined;
    const timer = window.setInterval(() => refresh({ quiet: true }), seconds * 1000);
    return () => window.clearInterval(timer);
  }, [pollSeconds, refresh]);

  const formatValue = (value) => new Intl.NumberFormat(undefined, {
    style: 'currency', currency: 'INR', maximumFractionDigits: 2,
  }).format(Number(value || 0));
  const lastUpdated = dashboard?.generated_at ? new Date(dashboard.generated_at).toLocaleString() : '';

  return (
    <div className="portal-content">
      <div className="portal-content-header flex justify-between items-start flex-wrap gap-4">
        <div>
          <h2 className="portal-content-title">System Dashboard</h2>
          <p className="portal-content-subtitle">Global operational metrics from the SQMS database.</p>
        </div>
        <div className="flex flex-wrap gap-3 items-end">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted">Order period</span>
            <select aria-label="Order period" value={period} onChange={(event) => setPeriod(event.target.value)}>
              {WINDOWS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted">Auto refresh</span>
            <select aria-label="Auto refresh interval" value={pollSeconds} onChange={(event) => setPollSeconds(event.target.value)}>
              {POLL_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
          </label>
          <button type="button" className="btn btn-outline btn-sm" onClick={() => refresh()} disabled={loading}>
            {loading ? 'Loading…' : 'Refresh now'}
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="portal-card-box mb-4">
          <p>{error}</p>
          <button type="button" className="btn btn-outline btn-sm mt-3" onClick={() => refresh()}>Try again</button>
        </div>
      )}

      {loading && !dashboard ? (
        <p role="status" aria-live="polite">Loading system metrics…</p>
      ) : dashboard ? (
        <>
          <p className="text-xs text-muted mb-4" aria-live="polite">
            Snapshot generated {lastUpdated}. Order summaries cover {WINDOWS.find((item) => item.value === dashboard.window)?.label.toLowerCase()}.
          </p>
          <div className="portal-cards-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
            <MetricCard title="Canteens" {...dashboard.canteens} />
            <MetricCard title="Counters" {...dashboard.counters} />
            <MetricCard title="Users" {...dashboard.users} />
            <section className="portal-card-box metric-card" aria-label="Queue metrics">
              <h3 className="card-box-title">Active queue</h3>
              <p className="metric-value text-3xl font-extrabold">{dashboard.queue.waiting_orders}</p>
              <p className="metric-subtext text-xs text-muted">Waiting orders · {dashboard.queue.active_sessions} active sessions</p>
            </section>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <section className="portal-card-box p-5" aria-labelledby="order-summary-title">
              <h3 id="order-summary-title" className="card-box-title mb-4">Orders · {dashboard.orders.total}</h3>
              <dl className="grid grid-cols-2 gap-3">
                {ORDER_STATUSES.map((status) => (
                  <div key={status} className="flex justify-between gap-3">
                    <dt>{status.replaceAll('_', ' ')}</dt><dd>{dashboard.orders.by_status[status] || 0}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-4 font-semibold">Order value (not payments collected): {formatValue(dashboard.orders.order_value_non_cancelled)}</p>
              <p className="text-xs text-muted mt-1">Cancelled order value: {formatValue(dashboard.orders.cancelled_order_value)}</p>
            </section>

            <section className="portal-card-box p-5" aria-labelledby="role-summary-title">
              <h3 id="role-summary-title" className="card-box-title mb-4">Users by role</h3>
              <dl className="flex flex-col gap-3">
                {dashboard.users_by_role.map((item) => (
                  <div key={item.role} className="flex justify-between gap-3">
                    <dt>{ROLE_LABELS[item.role] || item.role}</dt>
                    <dd>{item.total} <span className="text-xs text-muted">({item.active} active)</span></dd>
                  </div>
                ))}
              </dl>
            </section>
          </div>
        </>
      ) : null}

      <nav aria-label="Super Admin management" className="flex flex-wrap gap-4 mt-6">
        <Link to="/super-admin/canteens" className="btn btn-subtle">Manage canteens</Link>
        <Link to="/super-admin/users" className="btn btn-subtle">Manage users</Link>
      </nav>
    </div>
  );
}
