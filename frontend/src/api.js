
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api';

let accessToken = null;

export function setToken(token) {
  accessToken = token;
}

export function clearToken() {
  accessToken = null;
}

export async function apiRequest(endpoint, options = {}) {
  const headers = { ...options.headers };

  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
  }

  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,
    headers,
  });

  const data = await response.json().catch(() => null);

  if (!response.ok) {
    const error = new Error(
      data?.error?.message || `Request failed (${response.status}).`
    );
    error.status = response.status;
    throw error;
  }

  return data;
}

export async function login(email, password) {
  const data = await apiRequest('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });

  setToken(data.access_token);
  return data.user;
}

export function getCurrentUser() {
  return apiRequest('/auth/me');
}

export async function logout() {
  try {
    await apiRequest('/auth/logout', {
      method: 'POST',
    });
  } finally {
    clearToken();
  }
}


export function searchPolicies(query, country, category) {
  const params = new URLSearchParams();

  if (query) params.set('query', query);
  if (country) params.set('country', country);
  if (category) params.set('category', category);

  return apiRequest(`/policies/search?${params.toString()}`);
}

export function getPolicy(id) {
  return apiRequest(`/policies/${id}`);
}


export function askAdvisor(question, country, category, previousQuestion = null) {
  return apiRequest('/advisor/ask', {
    method: 'POST',
    body: JSON.stringify({
      question,
      country,
      category: category || null,
      previous_question: previousQuestion,
    }),
  });
}


export function listPolicies(page = 1) {
  return apiRequest(`/policies?page=${page}&page_size=20`);
}

export function createPolicy(policy) {
  return apiRequest('/policies', {
    method: 'POST',
    body: JSON.stringify(policy),
  });
}

export function updatePolicy(id, policy) {
  return apiRequest(`/policies/${id}`, {
    method: 'PUT',
    body: JSON.stringify(policy),
  });
}

export function archivePolicy(id) {
  return apiRequest(`/policies/${id}/archive`, {
    method: 'PATCH',
  });
}


export function uploadDocument(file, title, country, category) {
  const formData = new FormData();

  formData.append('file', file);
  formData.append('title', title);
  formData.append('country', country);
  formData.append('category', category);

  return apiRequest('/documents/upload', {
    method: 'POST',
    body: formData,
  });
}

export function getExtraction(documentId) {
  return apiRequest(`/documents/${documentId}/extraction`);
}

export function reviewDocument(documentId, fields) {
  return apiRequest(`/documents/${documentId}/review`, {
    method: 'PUT',
    body: JSON.stringify({
      fields,
      submit_for_approval: true,
    }),
  });
}


export function getPolicyUpdate(updateId) {
  return apiRequest(`/updates/${updateId}`);
}

export function decidePolicyUpdate(updateId, decision, comment) {
  return apiRequest(`/updates/${updateId}/decision`, {
    method: 'POST',
    body: JSON.stringify({
      decision,
      comment,
    }),
  });
}


export function listEscalations(page = 1) {
  return apiRequest(`/escalations?page=${page}&page_size=20`);
}

export function createEscalation(question, country, category) {
  return apiRequest('/escalations', {
    method: 'POST',
    body: JSON.stringify({
      question,
      country,
      prior_answer: null,
      source_ids: [],
      context: { category },
    }),
  });
}

export function getEscalation(id) {
  return apiRequest(`/escalations/${id}`);
}

export function respondToEscalation(id, response, action, targetRole) {
  return apiRequest(`/escalations/${id}/respond`, {
    method: 'POST',
    body: JSON.stringify({
      response,
      action,
      ...(action === 'forward' && targetRole ? { target_role: targetRole } : {}),
    }),
  });
}


export function importData(file) {
  const formData = new FormData();
  formData.append('file', file);

  return apiRequest('/admin/import', {
    method: 'POST',
    body: formData,
  });
}

export function createBackup() {
  return apiRequest('/admin/backup', {
    method: 'POST',
    body: JSON.stringify({ confirm: true }),
  });
}

export function listBackups() {
  return apiRequest('/admin/backups');
}

export function restoreBackup(backupId) {
  return apiRequest('/admin/restore', {
    method: 'POST',
    body: JSON.stringify({
      backup_id: backupId,
      confirm: true,
    }),
  });
}
