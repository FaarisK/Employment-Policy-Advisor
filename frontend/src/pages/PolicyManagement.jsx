
import { useState, useEffect } from 'react';
import {
  listPolicies,
  createPolicy,
  updatePolicy,
  archivePolicy,
} from '../api';
import '../styles/PolicyManagement.css';

const emptyForm = {
  title: '',
  country: 'US',
  category: 'leave',
  summary: '',
  content: '',
};

export default function PolicyManagement({ user }) {
  const [policies, setPolicies] = useState([]);
  const [form, setForm] = useState({ ...emptyForm });
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);

  const authorized = [
    'people_operations',
    'people_function_leader',
  ].includes(user.role);

  async function loadPolicies(pageNumber = 1) {
    setLoading(true);
    setError('');

    try {
      const data = await listPolicies(pageNumber);
      setPolicies(data.items || []);
      setTotal(data.total || 0);
      setPage(pageNumber);
    } catch (err) {
      setError(
        err.status === 403
          ? 'Permission denied.'
          : err.message
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (authorized) loadPolicies();
  }, [authorized]);

  function handleChange(e) {
    setForm({
      ...form,
      [e.target.name]: e.target.value,
    });
  }

  function openCreateForm() {
    setForm({ ...emptyForm });
    setEditingId(null);
    setShowForm(true);
    setError('');
    setSuccess('');
  }

  function openEditForm(policy) {
    setEditingId(policy.id);

    setForm({
      title: policy.title,
      country: policy.country,
      category: policy.category,
      summary: policy.summary || '',
        content: policy.content || '',
    });

    setShowForm(true);
    setError('');
    setSuccess('');
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setLoading(true);
    setError('');
    setSuccess('');

    try {
      if (editingId !== null) {
        const data = await updatePolicy(editingId, {
  title: form.title,
  country: form.country,
  category: form.category,
  summary: form.summary,
});

        setSuccess(
          data.approval_required
            ? 'Changes submitted for approval.'
            : 'Policy updated successfully.'
        );
      } else {
        await createPolicy(form);
        setSuccess('Policy draft created successfully.');
      }

      setShowForm(false);
      setForm({ ...emptyForm });
      await loadPolicies(page);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleArchive(policy) {
    if (!window.confirm(`Archive "${policy.title}"?`)) {
      return;
    }

    setLoading(true);
    setError('');
    setSuccess('');

    try {
      await archivePolicy(policy.id);
      setSuccess('Policy archived successfully.');
      await loadPolicies(page);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  const filteredPolicies = policies.filter((policy) =>
    `${policy.title} ${policy.country} ${policy.category}`
      .toLowerCase()
      .includes(search.toLowerCase())
  );

  if (!authorized) {
    return (
      <div className="search-error">
        Permission denied. You cannot manage policies.
      </div>
    );
  }

  return (
    <div className="management-page">
      <h1>Policy Management</h1>

      <p className="page-description">
        Create, edit, and archive employment policy records.
      </p>

      {error && (
        <div className="search-error" role="alert">
          {error}
        </div>
      )}

      {success && (
        <div className="management-success" role="status">
          {success}
        </div>
      )}

      <div className="content-card">
        <div className="management-toolbar">
          <input
            aria-label="Filter policies on this page"
            placeholder="Filter policies on this page..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />

          <button
            className="view-policy-button"
            disabled={loading}
            onClick={() => loadPolicies(page)}
          >
            Refresh
          </button>

          <button
            className="primary-button"
            onClick={openCreateForm}
            disabled={loading}
          >
            + Create Policy
          </button>
        </div>

        {loading && <p>Loading policy records...</p>}

        <div className="management-table-wrapper">
          <table className="management-table">
            <thead>
              <tr>
                <th>Policy Title</th>
                <th>Country</th>
                <th>Category</th>
                <th>Version</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>

            <tbody>
              {filteredPolicies.map((policy) => (
                <tr key={policy.id}>
                  <td>{policy.title}</td>
                  <td>{policy.country}</td>
                  <td>{policy.category}</td>
                  <td>{policy.current_version ?? '—'}</td>

                  <td>
                    <span
                      className={`policy-status ${policy.status}`}
                    >
                      {policy.status?.replaceAll('_', ' ')}
                    </span>
                  </td>

                  <td className="management-actions">
                    <button
                      className="view-policy-button"
                      disabled={loading || policy.status === 'archived'}
                      onClick={() => openEditForm(policy)}
                    >
                      Edit
                    </button>

                    <button
                      className="archive-button"
                      disabled={loading || policy.status === 'archived'}
                      onClick={() => handleArchive(policy)}
                    >
                      Archive
                    </button>
                  </td>
                </tr>
              ))}

              {!loading && !error && filteredPolicies.length === 0 && (
                <tr>
                  <td colSpan="6">No policies found.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="management-pagination">
          <button
            className="view-policy-button"
            disabled={loading || page <= 1}
            onClick={() => loadPolicies(page - 1)}
          >
            Previous
          </button>

          <span>Page {page} | {total} records</span>

          <button
            className="view-policy-button"
            disabled={loading || page * 20 >= total}
            onClick={() => loadPolicies(page + 1)}
          >
            Next
          </button>
        </div>
      </div>

      {showForm && (
        <div className="content-card management-form">
          <h2>
            {editingId !== null ? 'Edit Policy' : 'Create Policy'}
          </h2>

          <p className="page-description">
            Policy changes must follow the approval process.
          </p>

          <form onSubmit={handleSubmit}>
            <label htmlFor="policy-title">Policy title</label>
            <input
              id="policy-title"
              name="title"
              value={form.title}
              onChange={handleChange}
              required
            />

            <label htmlFor="policy-country">Country</label>
            <select
              id="policy-country"
              name="country"
              value={form.country}
              onChange={handleChange}
            >
              <option value="US">United States</option>
              <option value="GB">United Kingdom</option>
              <option value="DE">Germany</option>
              <option value="IN">India</option>
              <option value="BE">Belgium</option>
            </select>

            <label htmlFor="policy-category">Category</label>
            <select
              id="policy-category"
              name="category"
              value={form.category}
              onChange={handleChange}
            >
              <option value="leave">Leave</option>
              <option value="remote_work">Remote Work</option>
              <option value="working_hours">Working Hours</option>
              <option value="benefits">Benefits</option>
            </select>

            <label htmlFor="policy-summary">Policy summary</label>
<textarea
  id="policy-summary"
  name="summary"
  value={form.summary}
  onChange={handleChange}
  required
/>

{editingId === null && (
  <>
    <label htmlFor="policy-content">Policy content</label>
    <textarea
      id="policy-content"
      name="content"
      value={form.content}
      onChange={handleChange}
      placeholder="Enter the full employment policy..."
      rows={6}
      required
    />
  </>
)}

            <button
              className="primary-button"
              type="submit"
              disabled={loading}
            >
              {loading ? 'Saving...' : 'Save Policy'}
            </button>

            <button
              className="view-policy-button"
              type="button"
              disabled={loading}
              onClick={() => setShowForm(false)}
            >
              Cancel
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
