
import { useState } from 'react';
import { login } from '../api';
import '../styles/Login.css';

export default function Login({ onLogin }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      const user = await login(email, password);
      onLogin(user);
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

  return (
    <div className="login-page">
      <section className="login-left">
        <div className="login-brand">
          <span className="brand-logo">EP</span>
          Employment Policy Advisor
        </div>

        <div className="login-intro">
          <h1>
            Employment policies, made easier to understand.
          </h1>
          <p>
            Search approved policies, ask questions, review
            trusted sources, and connect with People Operations
            when additional assistance is needed.
          </p>
        </div>

        <footer>
          Developed for Sabre Corporation | SE 4485
        </footer>
      </section>

      <section className="login-right">
        <form className="login-form" onSubmit={handleSubmit}>
          <h2>Welcome back</h2>
          <p>Sign in to access employment policy information.</p>

          {error && (
            <div className="login-error" role="alert">
              {error}
            </div>
          )}

          <label htmlFor="email">Company email</label>
          <input
            id="email"
            type="email"
            placeholder="employee@example.test"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />

          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            placeholder="Enter your password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />

          <button type="submit" disabled={loading}>
            {loading ? 'Signing in...' : 'Sign in'}
          </button>
        </form>
      </section>
    </div>
  );
}
