
import { useState } from 'react';
import { askAdvisor, getPolicy } from '../api';
import '../styles/AskAdvisor.css';

export default function AskAdvisor({ user }) {
  const [question, setQuestion] = useState('');
  const [country, setCountry] = useState(user.country || 'US');
  const [category, setCategory] = useState('');
  const [answer, setAnswer] = useState(null);
  const [previousQuestion, setPreviousQuestion] = useState(null);
  const [selectedPolicy, setSelectedPolicy] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function handleSubmit(e) {
    e.preventDefault();
    setLoading(true);
    setError('');
    setAnswer(null);
    setSelectedPolicy(null);

    try {
      const data = await askAdvisor(
        question,
        country,
        category,
        previousQuestion
      );

      setAnswer(data);
      setPreviousQuestion(question);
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

  async function viewSource(source) {
    setLoading(true);
    setError('');
    setSelectedPolicy(null);

    try {
      const data = await getPolicy(source.policy_id);

      if (data.policy.current_version !== source.version) {
        throw new Error(
          'The cited version differs from the current policy version.'
        );
      }

      setSelectedPolicy(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="advisor-page">
      <h1>Ask the Employment Policy Advisor</h1>

      <p className="page-description">
        Receive an answer grounded in approved
        employment policy sources.
      </p>

      {error && (
        <div className="search-error" role="alert">
          {error}
        </div>
      )}

      <div className="advisor-grid">
        <div className="content-card advisor-form-card">
          <h2>Ask a question</h2>

          <form onSubmit={handleSubmit}>
            <label htmlFor="question">Policy question</label>

            <textarea
              id="question"
              placeholder="How much parental leave can an employee receive?"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              required
            />

            <label htmlFor="advisor-country">
              Applicable country
            </label>

            <select
              id="advisor-country"
              value={country}
              onChange={(e) => {
                setCountry(e.target.value);
                setPreviousQuestion(null);
              }}
            >
              <option value="US">United States</option>
              <option value="GB">United Kingdom</option>
              <option value="DE">Germany</option>
              <option value="IN">India</option>
              <option value="BE">Belgium</option>
            </select>

            <label htmlFor="advisor-category">Category</label>

            <select
              id="advisor-category"
              value={category}
              onChange={(e) => {
                setCategory(e.target.value);
                setPreviousQuestion(null);
              }}
            >
              <option value="">All categories</option>
              <option value="leave">Leave</option>
              <option value="remote_work">Remote Work</option>
              <option value="working_hours">Working Hours</option>
              <option value="benefits">Benefits</option>
            </select>

            <button
              className="primary-button"
              type="submit"
              disabled={loading || !question.trim()}
            >
              {loading
                ? 'Generating answer...'
                : 'Generate supported answer'}
            </button>

            <button
              type="button"
              className="view-policy-button"
              disabled={loading}
              onClick={() => {
                setQuestion('');
                setPreviousQuestion(null);
                setAnswer(null);
                setSelectedPolicy(null);
                setError('');
              }}
            >
              New question
            </button>
          </form>
        </div>

        <div className="content-card advisor-answer">
          <h2>Answer</h2>

          {!answer && !loading && (
            <div className="advisor-notice">
              Submit a question to view the generated
              answer and its supporting sources.
            </div>
          )}

          {loading && (
            <div className="advisor-notice">
              Processing your request. Please wait...
            </div>
          )}

          {answer && (
            <>
              {answer.status === 'answered' ? (
                <div className="answer-text">
                  {answer.answer}
                </div>
              ) : (
                <div className="advisor-warning">
                  {answer.status === 'needs_clarification'
                    ? 'More information is needed. Please refine your question.'
                    : 'There is insufficient approved policy information to provide a supported answer.'}
                </div>
              )}

              {answer.sources?.length > 0 && (
                <div className="advisor-sources">
                  <h3>Supporting policy sources</h3>

                  {answer.sources.map((source) => (
                    <div
                      className="source-card"
                      key={source.source_id}
                    >
                      <strong>{source.title}</strong>
                      <p>Version: {source.version}</p>
                      <p>{source.section}</p>
                      <p>{source.excerpt}</p>

                      <button
                        className="view-policy-button"
                        disabled={loading}
                        onClick={() => viewSource(source)}
                      >
                        View source
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}

          {selectedPolicy && (
            <div className="source-card">
              <h3>{selectedPolicy.policy.title}</h3>
              <p>{selectedPolicy.policy.summary}</p>
              <p>
                Country: {selectedPolicy.policy.country}
              </p>
              <p>
                Version: {selectedPolicy.policy.current_version}
              </p>

              <button
                className="view-policy-button"
                onClick={() => setSelectedPolicy(null)}
              >
                Close source
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
