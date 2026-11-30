
import { useState } from 'react';
import {
  importData,
  createBackup,
  listBackups,
  restoreBackup,
} from '../api';
import '../styles/DataAdministration.css';

export default function DataAdministration({ user }) {
  const [file, setFile] = useState(null);
  const [country, setCountry] = useState('US');
  const [backups, setBackups] = useState([]);
  const [backupId, setBackupId] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const authorized = [
    'people_operations',
    'people_function_leader',
  ].includes(user.role);

  async function runAction(action) {
    setLoading(true);
    setError('');
    setSuccess('');

    try {
      await action();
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

  function handleImport(e) {
    e.preventDefault();

    if (!file) {
      setError('Please select a file.');
      return;
    }

    runAction(async () => {
      const data = await importData(file);

      setSuccess(
        `Import status: ${data.status}. Imported: ${data.imported_count}. Rejected: ${data.rejected_count}.`
      );
    });
  }

  function handleExport() {
    runAction(async () => {
      const token = localStorage.getItem('access_token');

      const response = await fetch(
        `/api/admin/export?country=${country}&format=csv`,
        {
          headers: {
            Authorization: `Bearer ${token}`,
          },
        }
      );

      if (!response.ok) {
        throw new Error(
          `Export failed (${response.status}).`
        );
      }

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');

      link.href = url;
      link.download = `policies-${country}.csv`;

      document.body.appendChild(link);
      link.click();
      link.remove();

      URL.revokeObjectURL(url);

      setSuccess('Export downloaded successfully.');
    });
  }

  function handleBackup() {
    if (!window.confirm('Create a database backup?')) {
      return;
    }

    runAction(async () => {
      const data = await createBackup();

      setSuccess(
        `Backup #${data.backup_id}. Status: ${data.status}.`
      );
    });
  }

  function handleListBackups() {
    runAction(async () => {
      const data = await listBackups();
      setBackups(data.items || []);
    });
  }

  function handleRestore() {
    if (!backupId) {
      setError('Please select a backup.');
      return;
    }

    if (!window.confirm(
      'Restoring a backup may replace existing data. Continue?'
    )) {
      return;
    }

    runAction(async () => {
      const data = await restoreBackup(Number(backupId));

      setSuccess(
        `Restore status: ${data.status}.`
      );
    });
  }

  if (!authorized) {
    return (
      <div className="search-error">
        Permission denied. You cannot access data administration.
      </div>
    );
  }

  return (
    <div className="admin-page">
      <h1>Data Administration</h1>

      <p className="page-description">
        Manage policy data transfers, backups,
        and database recovery.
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

      {loading && <p>Processing request...</p>}

      <div className="admin-grid">
        <div className="content-card admin-card">
          <h2>Import Policy Data</h2>

          <p>
            Upload policy records for validation
            and processing.
          </p>

          <form onSubmit={handleImport}>
            <label>Import file</label>

            <input
              type="file"
              accept=".csv,.json"
              onChange={(e) => setFile(e.target.files[0])}
              required
            />

            <div className="advisor-notice">
              Imported policies must follow the
              required review and approval process.
            </div>

            <button
              className="primary-button"
              disabled={loading}
            >
              Import Data
            </button>
          </form>
        </div>

        <div className="content-card admin-card">
          <h2>Export Policy Data</h2>

          <p>
            Download authorized policy records
            in CSV format.
          </p>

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

          <button
            className="primary-button"
            disabled={loading}
            onClick={handleExport}
          >
            Export CSV
          </button>
        </div>

        <div className="content-card admin-card">
          <h2>Database Backup</h2>

          <p>
            Create a backup of the database
            for recovery purposes.
          </p>

          <div className="advisor-notice">
            Backups help protect policy records
            against accidental data loss.
          </div>

          <button
            className="primary-button"
            disabled={loading}
            onClick={handleBackup}
          >
            Create Backup
          </button>
        </div>

        <div className="content-card admin-card">
          <h2>Database Restore</h2>

          <p>
            Select an available backup to restore.
          </p>

          <button
            className="view-policy-button"
            disabled={loading}
            onClick={handleListBackups}
          >
            Load Available Backups
          </button>

          <label>Available backups</label>

          <select
            value={backupId}
            onChange={(e) => setBackupId(e.target.value)}
          >
            <option value="">Select a backup</option>

            {backups.map((backup) => (
              <option
                key={backup.backup_id}
                value={backup.backup_id}
                disabled={!backup.validated}
              >
                Backup #{backup.backup_id}
                {' - '}
                {backup.created_at}
              </option>
            ))}
          </select>

          <div className="admin-warning">
            Warning: Restoring a backup may replace
            existing database records.
          </div>

          <button
            className="archive-button"
            disabled={loading || !backupId}
            onClick={handleRestore}
          >
            Restore Backup
          </button>
        </div>
      </div>
    </div>
  );
}
