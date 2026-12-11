import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { createCanteen, listCanteens, updateCanteen } from '../../services/canteenService.js';

const emptyDraft = { name: '', code: '', location: '', opening_time: '', closing_time: '' };

function timeField(value) {
  return value ? String(value).slice(0, 5) : '';
}

export default function SuperAdminCanteens() {
  const { token } = useAuth();
  const [rows, setRows] = useState([]);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [editing, setEditing] = useState(null);
  const [draft, setDraft] = useState(emptyDraft);
  const [deactivateId, setDeactivateId] = useState(null);

  const load = useCallback(async (signal) => {
    setLoading(true);
    setError('');
    try {
      const result = await listCanteens({
        token, page, size: 20, search,
        isActive: statusFilter === 'all' ? undefined : statusFilter === 'active',
        signal,
      });
      setRows(result.items);
      setPages(Math.max(1, result.pages || 1));
    } catch (err) {
      if (err.name !== 'AbortError') setError(err.message || 'Unable to load canteens.');
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [page, search, statusFilter, token]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const resetEditor = () => {
    setEditing(null);
    setDraft(emptyDraft);
  };

  const startEdit = (canteen) => {
    setEditing(canteen);
    setDraft({
      name: canteen.name,
      code: canteen.code,
      location: canteen.location || '',
      opening_time: timeField(canteen.opening_time),
      closing_time: timeField(canteen.closing_time),
    });
    setNotice('');
  };

  const submit = async (event) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    const payload = {
      name: draft.name.trim(),
      location: draft.location.trim() || null,
      opening_time: draft.opening_time || null,
      closing_time: draft.closing_time || null,
    };
    try {
      if (editing) {
        await updateCanteen(editing.id, payload, { token });
        setNotice(`Updated ${draft.name.trim()}.`);
      } else {
        await createCanteen({ ...payload, code: draft.code.trim().toUpperCase(), is_active: true }, { token });
        setNotice(`Created ${draft.name.trim()}.`);
      }
      resetEditor();
      await load();
    } catch (err) {
      setError(err.status === 409
        ? `${err.message} Resolve active sessions or outstanding orders before deactivation or retry.`
        : err.message || 'Unable to save canteen.');
    } finally {
      setSaving(false);
    }
  };

  const toggleActive = async (canteen) => {
    if (saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      await updateCanteen(canteen.id, { is_active: !canteen.is_active }, { token });
      setNotice(`${canteen.name} ${canteen.is_active ? 'deactivated' : 'activated'}.`);
      setDeactivateId(null);
      await load();
    } catch (err) {
      setError(err.status === 409
        ? `${err.message} Close active sessions and complete or cancel outstanding orders first.`
        : err.message || 'Unable to change canteen status.');
    } finally {
      setSaving(false);
    }
  };

  const applySearch = (event) => {
    event.preventDefault();
    setPage(1);
    setSearch(query.trim());
  };

  return (
    <div className="portal-content sqms-ops-page sqms-super-admin-page">
      <div className="portal-content-header flex justify-between items-start flex-wrap gap-4">
        <div>
          <h2 className="portal-content-title">Canteen Management</h2>
          <p className="portal-content-subtitle">Manage canteens and their settings.</p>
        </div>
        <button type="button" className="btn btn-primary btn-sm" onClick={() => { resetEditor(); setNotice(''); setError(''); }}>
          Create canteen
        </button>
      </div>

      {error && <div role="alert" className="portal-card-box mb-4">{error}</div>}
      {notice && <div role="status" className="portal-card-box mb-4">{notice}</div>}

      <section className="portal-card-box p-5 mb-5" aria-labelledby="canteen-form-title">
        <h3 id="canteen-form-title" className="card-box-title mb-4">{editing ? `Edit ${editing.name}` : 'Create a canteen'}</h3>
        <form onSubmit={submit} className="canteen-editor-grid grid grid-cols-1 md:grid-cols-2 gap-4">
          <label className="flex flex-col gap-1">
            <span>Name</span>
            <input required maxLength={150} value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Code</span>
            <input required maxLength={50} disabled={Boolean(editing)} value={draft.code} onChange={(event) => setDraft({ ...draft, code: event.target.value })} />
          </label>
          <label className="flex flex-col gap-1 md:col-span-2">
            <span>Location</span>
            <input maxLength={255} value={draft.location} onChange={(event) => setDraft({ ...draft, location: event.target.value })} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Opening time</span>
            <input type="time" value={draft.opening_time} onChange={(event) => setDraft({ ...draft, opening_time: event.target.value })} />
          </label>
          <label className="flex flex-col gap-1">
            <span>Closing time</span>
            <input type="time" value={draft.closing_time} onChange={(event) => setDraft({ ...draft, closing_time: event.target.value })} />
          </label>
          <div className="md:col-span-2 flex flex-wrap gap-3">
            <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Saving…' : editing ? 'Save changes' : 'Create canteen'}</button>
            {editing && <button type="button" className="btn btn-outline" onClick={resetEditor} disabled={saving}>Cancel edit</button>}
          </div>
        </form>
      </section>

      <section className="portal-card-box p-5" aria-labelledby="canteen-list-title">
        <div className="flex flex-wrap justify-between items-end gap-4 mb-4">
          <h3 id="canteen-list-title" className="card-box-title">All canteens</h3>
          <form onSubmit={applySearch} className="canteen-list-toolbar flex flex-wrap gap-2 items-end">
            <label className="flex flex-col gap-1">
              <span className="text-xs text-muted">Search name, code or location</span>
              <input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={100} />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-xs text-muted">Status</span>
              <select value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value); setPage(1); }}>
                <option value="all">All statuses</option>
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
              </select>
            </label>
            <button className="btn btn-outline btn-sm" type="submit">Search</button>
          </form>
        </div>

        {loading ? <p role="status" aria-live="polite">Loading canteens…</p> : rows.length === 0 ? (
          <div className="py-8 text-center">No canteens match these filters.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead><tr><th>Name</th><th>Code</th><th>Location</th><th>Status</th><th>Hours</th><th>Actions</th></tr></thead>
              <tbody>
                {rows.map((canteen) => (
                  <tr key={canteen.id}>
                    <td>{canteen.name}</td>
                    <td>{canteen.code}</td>
                    <td>{canteen.location || '—'}</td>
                    <td>{canteen.is_active ? 'Active' : 'Inactive'}</td>
                    <td>{timeField(canteen.opening_time) || '—'} – {timeField(canteen.closing_time) || '—'}</td>
                    <td className="canteen-action-cell">
                      <div className="canteen-action-group">
                      <button type="button" className="btn btn-subtle btn-sm" onClick={() => startEdit(canteen)}>Edit</button>
                      <Link className="btn btn-subtle btn-sm" to={`/super-admin/canteens/${canteen.id}/administrators`}>Administrators</Link>
                      {canteen.is_active && deactivateId === canteen.id ? (
                        <>
                          <span className="text-xs text-muted">Requires no active sessions or outstanding orders.</span>
                          <button type="button" className="btn btn-danger btn-sm" onClick={() => toggleActive(canteen)} disabled={saving}>Confirm deactivation</button>
                          <button type="button" className="btn btn-outline btn-sm" onClick={() => setDeactivateId(null)}>Cancel</button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className={`btn btn-sm ${canteen.is_active ? 'btn-danger' : 'btn-outline'}`}
                          onClick={() => canteen.is_active ? setDeactivateId(canteen.id) : toggleActive(canteen)}
                          disabled={saving}
                        >{canteen.is_active ? 'Deactivate' : 'Activate'}</button>
                      )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="flex justify-between items-center mt-4">
          <span className="text-sm text-muted">Page {page} of {pages}</span>
          <div className="flex gap-2">
            <button type="button" className="btn btn-outline btn-sm" disabled={page <= 1 || loading} onClick={() => setPage((value) => value - 1)}>Previous</button>
            <button type="button" className="btn btn-outline btn-sm" disabled={page >= pages || loading} onClick={() => setPage((value) => value + 1)}>Next</button>
          </div>
        </div>
      </section>
    </div>
  );
}
