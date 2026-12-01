import React, { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';
import { lookupStaffCandidate } from '../../services/staffService.js';
import { superAdminService } from '../../services/superAdminService.js';

export default function SuperAdminCanteenAdmins() {
  const { canteenId } = useParams();
  const { token } = useAuth();
  const [assignments, setAssignments] = useState([]);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [email, setEmail] = useState('');
  const [candidate, setCandidate] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const load = useCallback(async (signal) => {
    setLoading(true);
    try {
      const result = await superAdminService.listCanteenAdministrators(canteenId, token, { page, size: 20, signal });
      setAssignments(result.items || []);
      setPages(Math.max(1, result.pages || 1));
      setError('');
    } catch (err) {
      if (err.name !== 'AbortError') setError(err.message || 'Unable to load administrator assignments.');
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [canteenId, page, token]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const findCandidate = async (event) => {
    event.preventDefault();
    setCandidate(null);
    setError('');
    setNotice('');
    try {
      const found = await lookupStaffCandidate(canteenId, email, { token });
      if (found.global_role !== 'CANTEEN_ADMIN') {
        setError('Only accounts with the CANTEEN_ADMIN role can be assigned as canteen administrators.');
        return;
      }
      setCandidate(found);
    } catch (err) {
      setError(err.message || 'No eligible administrator account was found.');
    }
  };

  const assign = async () => {
    if (!candidate || saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      await superAdminService.assignCanteenAdministrator(canteenId, candidate.user_id, token);
      setNotice(`${candidate.full_name} is assigned as a canteen administrator.`);
      setCandidate(null);
      setEmail('');
      await load();
    } catch (err) {
      setError(err.message || 'Unable to create the assignment.');
    } finally {
      setSaving(false);
    }
  };

  const setActive = async (assignment, isActive) => {
    if (saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      await superAdminService.setCanteenAdministratorActive(canteenId, assignment.assignment_id, isActive, token);
      setNotice(`${assignment.full_name}'s assignment was ${isActive ? 'restored' : 'revoked'}.`);
      await load();
    } catch (err) {
      setError(err.message || 'Unable to update the assignment.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="portal-content">
      <div className="portal-content-header flex justify-between items-start flex-wrap gap-4">
        <div>
          <h2 className="portal-content-title">Canteen Administrators</h2>
          <p className="portal-content-subtitle">Canteen #{canteenId}: assign or revoke an existing CANTEEN_ADMIN account.</p>
        </div>
        <Link to="/super-admin/canteens" className="btn btn-outline btn-sm">Back to canteens</Link>
      </div>

      {error && <div role="alert" className="portal-card-box mb-4">{error}</div>}
      {notice && <div role="status" className="portal-card-box mb-4">{notice}</div>}

      <section className="portal-card-box p-5 mb-5" aria-labelledby="assign-admin-title">
        <h3 id="assign-admin-title" className="card-box-title mb-3">Assign an administrator</h3>
        <form onSubmit={findCandidate} className="flex flex-wrap gap-3 items-end">
          <label className="flex flex-col gap-1">
            <span>Account email</span>
            <input type="email" required maxLength={255} value={email} onChange={(event) => setEmail(event.target.value)} />
          </label>
          <button type="submit" className="btn btn-outline" disabled={saving}>Find account</button>
        </form>
        {candidate && (
          <div className="mt-4 flex flex-wrap gap-3 items-center" role="status">
            <span>{candidate.full_name} · {candidate.email} · {candidate.global_role}</span>
            <button type="button" className="btn btn-primary btn-sm" onClick={assign} disabled={saving}>
              {saving ? 'Saving…' : 'Assign as administrator'}
            </button>
          </div>
        )}
      </section>

      <section className="portal-card-box p-5" aria-labelledby="assigned-admins-title">
        <h3 id="assigned-admins-title" className="card-box-title mb-4">Current and revoked assignments</h3>
        {loading ? <p role="status" aria-live="polite">Loading assignments…</p> : assignments.length === 0 ? (
          <p>No canteen administrator assignments are recorded.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead><tr><th>Administrator</th><th>Account status</th><th>Assignment</th><th>Action</th></tr></thead>
              <tbody>
                {assignments.map((assignment) => (
                  <tr key={assignment.assignment_id}>
                    <td>{assignment.full_name}<div className="text-xs text-muted">{assignment.email}</div></td>
                    <td>{assignment.user_is_active ? 'Active account' : 'Inactive account'}</td>
                    <td>{assignment.is_active ? 'Assigned' : 'Revoked'}</td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-outline btn-sm"
                        disabled={saving || (!assignment.is_active && !assignment.user_is_active)}
                        onClick={() => setActive(assignment, !assignment.is_active)}
                      >{assignment.is_active ? 'Revoke assignment' : 'Restore assignment'}</button>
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
