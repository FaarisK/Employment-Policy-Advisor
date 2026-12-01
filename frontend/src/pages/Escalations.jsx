
import { useState, useEffect } from 'react';
import {
  listEscalations,
  createEscalation,
  getEscalation,
  respondToEscalation,
} from '../api';
import '../styles/Escalations.css';

export default function Escalations({ user }) {
  const [items, setItems] = useState([]);
  const [question, setQuestion] = useState('');
  const [country, setCountry] = useState(user.country || 'US');
  const [category, setCategory] = useState('leave');
  const [selected, setSelected] = useState(null);
  const [response, setResponse] = useState('');
  const [targetRole, setTargetRole] = useState('people_function_leader');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const isReviewer = [
    'people_operations',
    'people_business_partner',
    'people_function_leader',
  ].includes(user.role);

  function showError(err) {
    setError(
      err.status === 404
        ? 'Escalation service is currently unavailable.'
        : err.status === 403
        ? 'Permission denied.'
        : err.message
    );
  }

  async function loadEscalations() {
    setLoading(true);
    setError('');

    try {
      const data = await listEscalations();
      setItems(data.items || []);
    } catch (err) {
      showError(err);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadEscalations();
  }, []);

  async function handleSubmit(e) {
    e.preventDefault();
    setLoading(true);
    setError('');
    setSuccess('');

    try {
      const data = await createEscalation(
        question,
        country,
        category
      );

      setSuccess(
        `Escalation #${data.escalation_id} submitted successfully.`
      );

      setQuestion('');
      await loadEscalations();
    } catch (err) {
      showError(err);
    } finally {
      setLoading(false);
    }
  }

  async function openEscalation(id) {
    setLoading(true);
    setError('');
    setSelected(null);
    setResponse('');

    try {
      const data = await getEscalation(id);
      setTargetRole(
        data.assigned_role === 'people_function_leader'
          ? 'people_business_partner'
          : 'people_function_leader'
      );
      setSelected({ id, data });
    } catch (err) {
      showError(err);
    } finally {
      setLoading(false);
    }
  }

  async function handleResponse(action) {
    if (!response.trim()) {
      setError('Please enter a response.');
      return;
    }

    setLoading(true);
    setError('');
    setSuccess('');

    try {
      await respondToEscalation(
        selected.id,
        response,
        action,
        targetRole
      );

      setSuccess('Escalation updated successfully.');
      setSelected(null);
      setResponse('');
      await loadEscalations();
    } catch (err) {
      showError(err);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="escalations-page">
      <h1>My Escalations</h1>

      <p className="page-description">
        Request additional assistance and track
        employment policy questions.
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

      <div className="escalations-grid">
        {!isReviewer && (
          <div className="content-card escalation-form">
            <h2>Submit an escalation</h2>

            <form onSubmit={handleSubmit}>
              <label>Policy question</label>

              <textarea
                placeholder="Describe your policy question..."
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                required
              />

              <label>Country</label>

              <select
                value={country}
                onChange={(e) => setCountry(e.target.value)}
              >
                <option value="US">United States</option>
                <option value="GB">United Kingdom</option>
                <option value="DE">Germany</option>
                <option value="IN">India</option>
                <option value="BE">Belgium</option>
              </select>

              <label>Category</label>

              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
              >
                <option value="leave">Leave</option>
                <option value="remote_work">Remote Work</option>
                <option value="working_hours">Working Hours</option>
                <option value="benefits">Benefits</option>
              </select>

              <div className="advisor-notice">
                Your request will be sent to People Operations.
                Do not include sensitive personal information.
              </div>

              <button
                className="primary-button"
                disabled={loading || !question.trim()}
              >
                {loading ? 'Submitting...' : 'Submit Escalation'}
              </button>
            </form>
          </div>
        )}

        <div className="content-card escalation-list">
          <div className="escalation-heading">
            <h2>
              {isReviewer
                ? 'Assigned Escalations'
                : 'Your Requests'}
            </h2>

            <button
              className="view-policy-button"
              onClick={loadEscalations}
              disabled={loading}
            >
              Refresh
            </button>
          </div>

          {loading && <p>Loading escalations...</p>}

          {!loading && !error && items.length === 0 && (
            <div className="advisor-notice">
              No escalation requests found.
            </div>
          )}

          {items.map((item) => (
            <div
              className="escalation-item"
              key={item.escalation_id}
            >
              <h3>Request #{item.escalation_id}</h3>

              <p>{item.question}</p>

              <span className="policy-status">
                {item.status?.replaceAll('_', ' ')}
              </span>

              <button
                className="view-policy-button"
                disabled={loading}
                onClick={() =>
                  openEscalation(item.escalation_id)
                }
              >
                View Details
              </button>
            </div>
          ))}
        </div>
      </div>

      {selected && (
        <div className="content-card escalation-form escalation-details">
          <h2>Escalation #{selected.id}</h2>

          <pre>
            {JSON.stringify(selected.data, null, 2)}
          </pre>

          {isReviewer && selected.data.status !== 'resolved' && (
            <>
              <label>Reviewer response</label>

              <textarea
                value={response}
                onChange={(e) => setResponse(e.target.value)}
                placeholder="Enter your response..."
              />

              <button
                className="primary-button"
                disabled={loading}
                onClick={() => handleResponse('resolve')}
              >
                Resolve
              </button>

              <button
                className="view-policy-button"
                disabled={loading}
                onClick={() =>
                  handleResponse('request_clarification')
                }
              >
                Request Clarification
              </button>

              <label htmlFor="forward-target">Forward to</label>

              <select
                id="forward-target"
                value={targetRole}
                onChange={(e) => setTargetRole(e.target.value)}
              >
                {selected.data.assigned_role !== 'people_function_leader' && (
                  <option value="people_function_leader">People Function Leader</option>
                )}
                {selected.data.assigned_role !== 'people_business_partner' && (
                  <option value="people_business_partner">People Business Partner</option>
                )}
              </select>

              <button
                className="view-policy-button"
                disabled={loading}
                onClick={() => handleResponse('forward')}
              >
                Forward
              </button>
            </>
          )}

          <button
            className="view-policy-button"
            onClick={() => setSelected(null)}
          >
            Close
          </button>
        </div>
      )}
    </div>
  );
}
