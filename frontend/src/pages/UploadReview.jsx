
import { useState } from 'react';
import {
  uploadDocument,
  getExtraction,
  reviewDocument,
} from '../api';
import '../styles/UploadReview.css';
import PolicyApproval from './PolicyApproval';

export default function UploadReview({ user }) {
  const [file, setFile] = useState(null);
  const [title, setTitle] = useState('');
  const [country, setCountry] = useState('US');
  const [category, setCategory] = useState('leave');

  const [documentId, setDocumentId] = useState(null);
  const [extraction, setExtraction] = useState(null);
  const [fields, setFields] = useState([]);
  const [submitted, setSubmitted] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const authorized = [
    'people_operations',
    'people_function_leader',
  ].includes(user.role);

  async function loadExtraction(id) {
    const data = await getExtraction(id);
    setExtraction(data);
    setFields(data.fields || []);
  }

  async function handleUpload(e) {
    e.preventDefault();

    if (!file) {
      setError('Please select a document.');
      return;
    }

    setLoading(true);
    setError('');
    setSuccess('');
    setExtraction(null);
    setFields([]);
    setDocumentId(null);
    setSubmitted(false);

    try {
      const data = await uploadDocument(
        file,
        title,
        country,
        category
      );

      setDocumentId(data.document_id);
      setSuccess('Document uploaded successfully.');

      await loadExtraction(data.document_id);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function refreshExtraction() {
    setLoading(true);
    setError('');

    try {
      await loadExtraction(documentId);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  function updateField(index, key, value) {
    setFields((previous) =>
      previous.map((field, i) =>
        i === index
          ? { ...field, [key]: value }
          : field
      )
    );
  }

  function addField() {
    setFields([
      ...fields,
      {
        name: '',
        value: '',
        source_page: 1,
      },
    ]);
  }

  async function submitReview(e) {
    e.preventDefault();
    setLoading(true);
    setError('');
    setSuccess('');

    try {
      const data = await reviewDocument(
        documentId,
        fields
      );

      setSubmitted(true);
      setSuccess(
        `Review submitted. Update ID: ${data.update_id}. Status: ${data.update_status}.`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  if (!authorized) {
    return (
      <div className="search-error">
        Permission denied. You cannot upload policy documents.
      </div>
    );
  }

  return (
    <div className="upload-page">
      <h1>Document Upload & AI Review</h1>

      <p className="page-description">
        Upload policy documents, review extracted
        information, and submit changes for approval.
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

      <div className="upload-grid">
        <div className="content-card upload-form">
          <h2>Upload a policy document</h2>

          <form onSubmit={handleUpload}>
            <label>Policy title</label>

            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Example: Employee Leave Policy"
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

            <div className="upload-file-area">
              <h3>Select policy document</h3>

              <input
                type="file"
                accept=".pdf,.docx"
                onChange={(e) => setFile(e.target.files[0])}
                required
              />

              <p>PDF or DOCX document</p>
            </div>

            <button
              className="primary-button"
              type="submit"
              disabled={loading}
            >
              {loading ? 'Processing...' : 'Upload & Extract'}
            </button>
          </form>
        </div>

        <div className="content-card upload-form">
          <h2>AI Extraction Review</h2>

          {!documentId && (
            <div className="advisor-notice">
              Upload a document to begin reviewing
              extracted policy information.
            </div>
          )}

          {loading && <p>Processing request...</p>}

          {documentId && (
            <>
              <p>Document ID: {documentId}</p>

              <p>
                Status: {extraction?.status || 'Awaiting extraction'}
              </p>

              <button
                className="view-policy-button"
                onClick={refreshExtraction}
                disabled={loading || submitted}
              >
                Refresh extraction
              </button>

              <form onSubmit={submitReview}>
                {fields.map((field, index) => (
                  <div className="extracted-field" key={index}>
                    <label>Field name</label>

                    <input
                      value={field.name}
                      onChange={(e) =>
                        updateField(index, 'name', e.target.value)
                      }
                      disabled={submitted || loading}
                      required
                    />

                    <label>Extracted information</label>

                    <textarea
                      value={field.value}
                      onChange={(e) =>
                        updateField(index, 'value', e.target.value)
                      }
                      disabled={submitted || loading}
                      required
                    />

                    <label>Source page</label>

                    <input
                      type="number"
                      min="1"
                      value={field.source_page ?? ''}
                      onChange={(e) =>
                        updateField(
                          index,
                          'source_page',
                          Number(e.target.value)
                        )
                      }
                      disabled={submitted || loading}
                      required
                    />
                  </div>
                ))}

                <button
                  className="view-policy-button"
                  type="button"
                  onClick={addField}
                  disabled={loading || submitted}
                >
                  + Add field manually
                </button>

                <button
                  className="primary-button"
                  type="submit"
                  disabled={
                    loading ||
                    submitted ||
                    fields.length === 0
                  }
                >
                  {submitted
                    ? 'Submitted'
                    : 'Submit for Approval'}
                </button>
              </form>
            </>
          )}
        </div>
      </div>
        <PolicyApproval user={user} />
    </div>
  );
}
