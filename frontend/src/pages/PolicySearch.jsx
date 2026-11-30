
import { useState } from 'react';
import { searchPolicies, getPolicy } from '../api';
import '../styles/PolicySearch.css';

export default function PolicySearch() {
  const [query, setQuery] = useState('');
  const [country, setCountry] = useState('');
  const [category, setCategory] = useState('');
  const [results, setResults] = useState([]);
  const [selectedPolicy, setSelectedPolicy] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [searched, setSearched] = useState(false);

  async function handleSearch(e) {
    e.preventDefault();
    setLoading(true);
    setError('');
    setSelectedPolicy(null);
    setResults([]);
    setSearched(false);

    try {
      const data = await searchPolicies(query, country, category);
      setResults(data.results || []);
      setSearched(true);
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

  async function viewPolicy(id) {
    setLoading(true);
    setError('');
    setSelectedPolicy(null);

    try {
      const data = await getPolicy(id);
      setSelectedPolicy(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="policy-search">
      <h1>Find an employment policy</h1>
      <p className="page-description">
        Search current, approved policies by keyword,
        country, or category.
      </p>

      <div className="search-banner">
        <h2>What policy are you looking for?</h2>
        <p>
          Results are limited to policy information
          you are authorized to view.
        </p>

        <form className="search-form" onSubmit={handleSearch}>
          <input
            aria-label="Search keywords"
            placeholder="Example: parental leave"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />

          <select
            aria-label="Country"
            value={country}
            onChange={(e) => setCountry(e.target.value)}
          >
            <option value="">All countries</option>
            <option value="US">United States</option>
            <option value="GB">United Kingdom</option>
            <option value="DE">Germany</option>
            <option value="IN">India</option>
            <option value="BE">Belgium</option>
          </select>

          <select
            aria-label="Category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">All categories</option>
            <option value="leave">Leave</option>
            <option value="remote_work">Remote Work</option>
            <option value="working_hours">Working Hours</option>
            <option value="benefits">Benefits</option>
          </select>

          <button type="submit" disabled={loading}>
            {loading ? 'Loading...' : 'Search'}
          </button>
        </form>
      </div>

      {error && (
        <div className="search-error" role="alert">
          {error}
        </div>
      )}

      <div className="results-heading">
        <h2>Policy results</h2>
        {searched && (
          <p>{results.length} approved policies found</p>
        )}
      </div>

      {loading && <p>Loading policy information...</p>}

      {!searched && !loading && !error && (
        <p>Enter a keyword or select a filter to begin.</p>
      )}

      {searched && results.length === 0 && (
        <div className="content-card">
          No matching policies found. Try refining your search.
        </div>
      )}

      {results.map((policy) => (
        <div className="policy-card" key={policy.id}>
          <div>
            <h3>{policy.title}</h3>
            <p>{policy.summary}</p>

            <div className="policy-tags">
              <span>{policy.country}</span>
              <span>{policy.category}</span>
              <span className="current-tag">Current</span>
            </div>
          </div>

          <button
            className="view-policy-button"
            onClick={() => viewPolicy(policy.id)}
            disabled={loading}
          >
            View policy
          </button>
        </div>
      ))}

      {selectedPolicy && (
        <div className="content-card policy-details">
          <button
            className="view-policy-button"
            onClick={() => setSelectedPolicy(null)}
          >
            Close
          </button>

          <h2>{selectedPolicy.policy.title}</h2>
          <p>{selectedPolicy.policy.summary}</p>
          <p>Country: {selectedPolicy.policy.country}</p>
          <p>Category: {selectedPolicy.policy.category}</p>
          <p>Status: {selectedPolicy.policy.status}</p>
          <p>
            Version: {selectedPolicy.policy.current_version}
          </p>

          <h3>Supporting sources</h3>

          {(selectedPolicy.sources || []).map((source) => (
            <div className="source-card" key={source.source_id}>
              <strong>{source.title}</strong>
              <p>{source.section}</p>
              <p>{source.excerpt}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
