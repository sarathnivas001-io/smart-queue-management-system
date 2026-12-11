import React, { useCallback, useEffect, useState } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { superAdminService } from '../../services/superAdminService.js';

const ROLES = ['CUSTOMER', 'STAFF', 'CANTEEN_ADMIN', 'SUPER_ADMIN'];

export default function SuperAdminUsers() {
  const { token } = useAuth();
  const [filters, setFilters] = useState({ search: '', role: '', isActive: '' });
  const [draft, setDraft] = useState(filters);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  const [creating, setCreating] = useState(false);
  const [createDraft, setCreateDraft] = useState({ full_name: '', email: '', password: '', role: 'STAFF' });

  const load = useCallback(async (signal) => {
    if (!token) return;
    setLoading(true);
    try {
      const response = await superAdminService.listGlobalUsers(token, {
        page, size: 20, ...filters, signal,
      });
      setResult(response);
      setError('');
    } catch (err) {
      if (err.name !== 'AbortError') setError(err.message || 'Unable to load users.');
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }, [filters, page, refreshKey, token]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const applyFilters = (event) => {
    event.preventDefault();
    setFilters(draft);
    setPage(1);
  };

  const mutate = async (user, action, value) => {
    const label = action === 'role' ? `change ${user.email}'s role to ${value}` : `${value ? 'activate' : 'deactivate'} ${user.email}`;
    if (!window.confirm(`Confirm: ${label}?`)) return;
    setError('');
    setNotice('');
    try {
      if (action === 'role') await superAdminService.setGlobalUserRole(user.id, value, token);
      else await superAdminService.setGlobalUserActive(user.id, value, token);
      setNotice(`Updated ${user.email}.`);
      setRefreshKey((current) => current + 1);
    } catch (err) {
      setError(err.message || `Unable to update ${user.email}.`);
    }
  };

  const createUser = async (event) => {
    event.preventDefault();
    setError('');
    setNotice('');
    setCreating(true);
    try {
      const created = await superAdminService.createGlobalUser(createDraft, token);
      setCreateDraft({ full_name: '', email: '', password: '', role: 'STAFF' });
      setNotice(`Created ${created.email} as ${created.role.replaceAll('_', ' ')}. Share the password securely with the account holder.`);
      setRefreshKey((current) => current + 1);
    } catch (err) {
      setError(err.message || 'Unable to create account.');
    } finally {
      setCreating(false);
    }
  };

  const pages = result ? Math.max(1, Math.ceil(result.total / result.size)) : 1;

  return (
    <div className="portal-content sqms-ops-page sqms-super-admin-page">
      <div className="portal-content-header">
        <div>
          <h2 className="portal-content-title">Global users</h2>
          <p className="portal-content-subtitle">Search users and manage roles.</p>
        </div>
      </div>

      <section className="portal-card-box p-4 mb-4" aria-labelledby="create-global-user-title">
        <h3 id="create-global-user-title" className="card-box-title mb-3">Create account</h3>
        <form onSubmit={createUser} className="global-user-create-form flex flex-wrap gap-3 items-end">
          <label className="flex flex-col gap-1">
            <span>Full name</span>
            <input required maxLength={150} autoComplete="name" value={createDraft.full_name} onChange={(event) => setCreateDraft({ ...createDraft, full_name: event.target.value })} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Email</span>
            <input required type="email" autoComplete="email" value={createDraft.email} onChange={(event) => setCreateDraft({ ...createDraft, email: event.target.value })} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Initial password</span>
            <input required type="password" minLength={8} maxLength={128} autoComplete="new-password" value={createDraft.password} onChange={(event) => setCreateDraft({ ...createDraft, password: event.target.value })} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Role</span>
            <select value={createDraft.role} onChange={(event) => setCreateDraft({ ...createDraft, role: event.target.value })}>
              {ROLES.map((role) => <option key={role} value={role}>{role.replaceAll('_', ' ')}</option>)}
            </select>
          </label>
          <button className="btn btn-primary" type="submit" disabled={creating}>{creating ? 'Creating…' : 'Create account'}</button>
        </form>
        <p className="text-sm text-muted mt-3">The password is shown once. Share it securely.</p>
      </section>

      <form onSubmit={applyFilters} className="portal-card-box global-user-filter-toolbar" aria-label="Filter global user accounts">
        <label className="global-user-filter-search">
          <span>Search name or email</span>
          <input type="search" value={draft.search} onChange={(event) => setDraft({ ...draft, search: event.target.value })} maxLength={100} />
        </label>
        <label className="global-user-filter-field">
          <span>Role</span>
          <select value={draft.role} onChange={(event) => setDraft({ ...draft, role: event.target.value })}>
            <option value="">All roles</option>
            {ROLES.map((role) => <option key={role} value={role}>{role.replaceAll('_', ' ')}</option>)}
          </select>
        </label>
        <label className="global-user-filter-field">
          <span>Account status</span>
          <select value={draft.isActive} onChange={(event) => setDraft({ ...draft, isActive: event.target.value })}>
            <option value="">All statuses</option>
            <option value="true">Active</option>
            <option value="false">Inactive</option>
          </select>
        </label>
        <button className="btn btn-primary global-user-filter-submit" type="submit">Apply filters</button>
      </form>

      {error && <p role="alert" className="portal-card-box">{error}</p>}
      {notice && <p role="status" aria-live="polite" className="portal-card-box">{notice}</p>}
      {loading && !result ? <p role="status" aria-live="polite">Loading users…</p> : null}

      {result && (
        <>
          <p className="text-sm text-muted mb-3" aria-live="polite">{result.total} accounts</p>
          <div className="portal-card-box overflow-x-auto">
            <table className="w-full">
              <caption className="sr-only">Global user accounts</caption>
              <thead><tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Role</th><th scope="col">Status</th><th scope="col">Created</th><th scope="col">Actions</th></tr></thead>
              <tbody>
                {result.items.map((user) => (
                  <tr key={user.id}>
                    <td>{user.full_name}</td>
                    <td>{user.email}</td>
                    <td>
                      <label>
                        <span className="sr-only">Role for {user.email}</span>
                        <select value={user.role} onChange={(event) => mutate(user, 'role', event.target.value)}>
                          {ROLES.map((role) => <option key={role} value={role}>{role.replaceAll('_', ' ')}</option>)}
                        </select>
                      </label>
                    </td>
                    <td>{user.is_active ? 'Active' : 'Inactive'}</td>
                    <td>{new Date(user.created_at).toLocaleDateString()}</td>
                    <td>
                      <button type="button" className={`btn btn-sm ${user.is_active ? 'btn-danger' : 'btn-outline'}`} onClick={() => mutate(user, 'status', !user.is_active)}>
                        {user.is_active ? 'Deactivate' : 'Activate'}
                      </button>
                    </td>
                  </tr>
                ))}
                {!result.items.length && <tr><td colSpan="6">No accounts match these filters.</td></tr>}
              </tbody>
            </table>
          </div>
          <nav aria-label="User pages" className="flex items-center gap-3 mt-4">
            <button type="button" className="btn btn-outline btn-sm" disabled={page <= 1 || loading} onClick={() => setPage((current) => current - 1)}>Previous</button>
            <span aria-live="polite">Page {page} of {pages}</span>
            <button type="button" className="btn btn-outline btn-sm" disabled={page >= pages || loading} onClick={() => setPage((current) => current + 1)}>Next</button>
          </nav>
        </>
      )}
    </div>
  );
}
