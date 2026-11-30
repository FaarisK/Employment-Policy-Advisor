
import { useState } from 'react';
import {
  getPolicyUpdate,
  decidePolicyUpdate,
} from '../api';
import '../styles/PolicyApproval.css';

export default function PolicyApproval({ user }) {
  const [updateId, setUpdateId] = useState('');
  const [update, setUpdate] = useState(null);
  const [comment, setComment] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  async function loadUpdate(e) {
    e.preventDefault();
    setLoading(true);
    setError('');
    setSuccess('');
    setUpdate(null);
    setComment('');

    try {
      const data = await getPolicyUpdate(updateId);
      setUpdate(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleDecision(decision) {
    if (decision === 'reject' && !comment.trim()) {
      setError('A comment is required when rejecting an update.');
      return;
    }

    if (!window.confirm(`Are you sure you want to ${decision} this update?`)) {
      return;
    }

    setLoading(true);
    setError('');
    setSuccess('');

    try {
      const data = await decidePolicyUpdate(
        update.update_id,
        decision,
        comment
      );

      setUpdate({
        ...update,
        status: data.status,
      });

      setSuccess(
        `Update ${data.status} successfully.`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  if (user.role !== 'people_function_leader') {
    return null;
  }

  return (
    <div className="content-card approval-card">
      <h2>Policy Update Approval</h2>

      <p className="page-description">
        Review proposed policy changes before publication.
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

      <form className="approval-search" onSubmit={loadUpdate}>
        <input
          type="number"
          min="1"
          placeholder="Enter update ID"
          aria-label="Update ID"
          value={updateId}
          onChange={(e) => setUpdateId(e.target.value)}
          required
        />

        <button
          className="primary-button"
          disabled={loading}
        >
          {loading ? 'Loading...' : 'Find Update'}
        </button>
      </form>

      {update && (
        <div className="approval-details">
          <h3>Update #{update.update_id}</h3>

          <p>Policy ID: {update.policy_id}</p>
          <p>Status: {update.status}</p>

          <h3>Proposed Changes</h3>

          <pre>
            {JSON.stringify(update.proposed_changes, null, 2)}
          </pre>

          <label htmlFor="approval-comment">
            Review comments
          </label>

          <textarea
            id="approval-comment"
            placeholder="Enter your review comments..."
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            disabled={loading || update.status !== 'pending_approval'}
          />

          <div className="approval-actions">
            <button
              className="approve-button"
              disabled={loading || update.status !== 'pending_approval'}
              onClick={() => handleDecision('approve')}
            >
              Approve Update
            </button>

            <button
              className="archive-button"
              disabled={loading || update.status !== 'pending_approval'}
              onClick={() => handleDecision('reject')}
            >
              Reject Update
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
