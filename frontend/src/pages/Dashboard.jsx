import { useState } from 'react';
import '../styles/Dashboard.css';
import PolicySearch from './PolicySearch';
import AskAdvisor from './AskAdvisor';
import PolicyManagement from './PolicyManagement';
import UploadReview from './UploadReview';
import Escalations from './Escalations';
import DataAdministration from './DataAdministration';

export default function Dashboard({ user, onLogout }) {
  const [activePage, setActivePage] = useState('Policy Search');

  const canManage = [
    'people_operations',
    'people_function_leader',
  ].includes(user.role);

  const roleNames = {
    employee: 'Employee / Manager',
    people_operations: 'People Operations',
    people_business_partner: 'People Business Partner',
    people_function_leader: 'People Function Leader',
  };

  const roleName = roleNames[user.role] || user.role;

  function navButton(page) {
    return (
      <button
        className={`nav-button ${activePage === page ? 'active' : ''}`}
        onClick={() => setActivePage(page)}
      >
        {page}
      </button>
    );
  }

  return (
    <div className="dashboard">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <span className="brand-logo">EP</span>
          Policy Advisor
        </div>

        <div className="nav-section">
          <h4>EMPLOYEE TOOLS</h4>
          {navButton('Policy Search')}
          {navButton('Ask the Advisor')}
          {navButton('My Escalations')}
        </div>

        {canManage && (
          <div className="nav-section">
            <h4>PEOPLE OPERATIONS</h4>
            {navButton('Policy Management')}
            {navButton('Upload & AI Review')}
            {navButton('Data Administration')}
          </div>
        )}

        <div className="sidebar-bottom">
          <div className="user-profile">
            <div className="avatar">
              {user.display_name?.charAt(0)}
            </div>
            <div>
              <strong>{user.display_name}</strong>
              <p>{roleName}</p>
            </div>
          </div>

          <button className="logout-button" onClick={onLogout}>
            Sign out
          </button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <strong>{activePage}</strong>

          <div className="topbar-right">
            <span className="environment">
              Demo environment
            </span>
            <span>{roleName}</span>
          </div>
        </header>

        
<div className="page-content">
  {activePage === 'Policy Search' ? (
  <PolicySearch />
) : activePage === 'Ask the Advisor' ? (
  <AskAdvisor user={user} />
) : activePage === 'Policy Management' ? (
  <PolicyManagement user={user} />
) : activePage === 'Upload & AI Review' ? (
  <UploadReview user={user} />
) : activePage === 'My Escalations' ? (
  <Escalations user={user} />
) : activePage === 'Data Administration' ? (
  <DataAdministration user={user} />
) : (
    <>
      <h1>{activePage}</h1>
      <p>Welcome, {user.display_name}.</p>
      <div className="content-card">
        This screen is under development.
      </div>
    </>
  )}
</div>
      </main>
    </div>
  );
}
