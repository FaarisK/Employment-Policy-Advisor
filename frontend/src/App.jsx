
import { useState } from 'react';
import Login from './pages/Login';
import Dashboard from './pages/Dashboard';
import { logout } from './api';

export default function App() {
  const [user, setUser] = useState(null);

  async function handleLogout() {
    try {
      await logout();
    } catch (err) {
      console.error(err);
    } finally {
      setUser(null);
    }
  }

  if (!user) {
    return <Login onLogin={setUser} />;
  }

  return (
    <Dashboard
      user={user}
      onLogout={handleLogout}
    />
  );
}

