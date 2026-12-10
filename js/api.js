import { interviewApiBase } from './runtime-config.mjs';

export const API_BASE_URL = (() => {
  const configured = window.INTERVIEW_API_BASE || interviewApiBase;
  if (typeof configured === 'string' && configured.trim()) return configured.trim().replace(/\/+$/, '');
  const { hostname: host, port } = window.location;
  const isLocal = host === '127.0.0.1' || host === 'localhost';
  return isLocal && ['4173', '5500'].includes(port) ? `http://${host}:8002/api` : '/api';
})();

function apiUrl(path) {
  const normalizedPath = path.startsWith('/api') ? path.replace(/^\/api/, '') : path;
  return `${API_BASE_URL}${normalizedPath.startsWith('/') ? normalizedPath : `/${normalizedPath}`}`;
}

// Remove the old browser credential during the cookie cutover.
try { window.localStorage.removeItem('interviewai_access_token'); } catch {}

let csrfToken;
let sessionMarker;
export function getSessionMarker() { return sessionMarker; }

function saveSession(session) {
  csrfToken = session.csrf_token;
  sessionMarker = Symbol('session');
  return session;
}

function clearSession() {
  csrfToken = undefined;
  sessionMarker = undefined;
}

function validationMessage(item) {
  if (typeof item === 'string') return item;
  if (item && typeof item === 'object') {
    const location = Array.isArray(item.loc) ? item.loc.filter(Boolean).join('.') : '';
    return location ? `${location}: ${item.msg || 'Invalid value'}` : (item.msg || item.message || item.detail || JSON.stringify(item));
  }
  return String(item);
}

export function normalizeApiError(error, fallback = 'Something went wrong. Please try again.') {
  if (error instanceof TypeError) return 'Unable to reach the server. Check your connection and try again.';
  if (error?.name === 'TimeoutError') return 'The request took too long. Please try again.';
  if (typeof error === 'string') return error;
  if (error?.detail) return Array.isArray(error.detail) ? error.detail.map(validationMessage).join('; ') : validationMessage(error.detail);
  if (Array.isArray(error)) return error.map(validationMessage).join('; ');
  if (error?.message && error.message !== '[object Object]') return error.message;
  return fallback;
}

export async function apiResponse(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  const method = options.method || 'GET';
  if (csrfToken && !['GET', 'HEAD', 'OPTIONS'].includes(method)) headers.set('X-CSRF-Token', csrfToken);
  const startedWith = sessionMarker;
  const response = await fetch(apiUrl(path), { ...options, headers, credentials: 'include' });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    if (startedWith && startedWith === sessionMarker && !path.startsWith('/api/auth/')
        && (response.status === 401 || detail?.detail === 'Verify your email to continue')) {
      clearSession();
      window.dispatchEvent(new Event('interviewai:session-expired'));
    }
    const error = new Error(normalizeApiError(detail, `Request failed with status ${response.status}`));
    error.status = response.status;
    error.detail = detail?.detail;
    error.retryAfter = response.headers.get('Retry-After');
    throw error;
  }
  return response;
}

export async function api(path, options = {}) {
  const response = await apiResponse(path, options);
  return response.status === 204 ? null : response.json();
}

export const voiceApi = {
  settings({ period, interviewerVoice, language, signal } = {}) {
    const params = new URLSearchParams();
    if (period) params.set('period', period);
    if (interviewerVoice) params.set('interviewer_voice', interviewerVoice);
    if (language === 'hi') params.set('language', language);
    return api(`/api/voice/settings${params.size ? `?${params}` : ''}`, { signal });
  },
  openLiveTranscription(language) {
    const url = new URL(apiUrl('/api/voice/transcribe/live'), window.location.href);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    if (language === 'hi') url.searchParams.set('language', language);
    return new WebSocket(url);
  },
  async synthesize(text, { questionId, interviewId, language, signal }) {
    const body = JSON.stringify({ text, question_id: questionId, interview_id: interviewId, language });
    const response = await apiResponse('/api/voice/synthesize', { method: 'POST', body, signal });
    if (!response.headers.get('Content-Type')?.startsWith('audio/')) throw new Error('The server did not return question audio.');
    return response.blob();
  },
  transcribe(recording, { signal, language, interviewId }) {
    const body = new FormData();
    body.append('audio', recording, 'answer');
    body.append('language', language);
    body.append('interview_id', interviewId);
    return api('/api/voice/transcribe', { method: 'POST', body, signal });
  },
};

function authPost(action, payload, signal) {
  return api(`/api/auth/${action}`, { method: 'POST', body: payload ? JSON.stringify(payload) : undefined, signal });
}

export const authApi = {
  register: payload => authPost('register', payload),
  guest: async () => saveSession(await authPost('guest')),
  convertGuest: async payload => {
    const result = await authPost('guest/convert', payload);
    return result.csrf_token ? saveSession(result) : result;
  },
  login: async payload => saveSession(await authPost('login', payload)),
  session: async () => saveSession(await api('/api/auth/session')),
  logout: async () => { await authPost('logout'); clearSession(); },
  resend: email => authPost('resend-verification', { email }, AbortSignal.timeout(15000)),
  verify: (token, password) => authPost('verify-email', { token, password }),
  verifyCode: async payload => {
    const result = await authPost('verify-email-code', payload, AbortSignal.timeout(15000));
    if (result.session) saveSession(result.session);
    return result;
  },
  forgot: email => authPost('forgot-password', { email }),
  reset: async payload => { await authPost('reset-password', payload); clearSession(); },
  setupMfa: password => authPost('mfa/setup', { password }),
  confirmMfa: async code => saveSession(await authPost('mfa/confirm', { code })),
  disableMfa: async payload => saveSession(await authPost('mfa/disable', payload)),
};

export const userApi = {
  profile: () => api('/api/user/profile'),
  saveTargetRole: target_role => api('/api/user/target-role', { method: 'PUT', body: JSON.stringify({ target_role }) }),
  credits: () => api('/api/user/credits'),
  removeData: () => api('/api/user/data', { method: 'DELETE' })
};

export const paymentApi = {
  createOrder: plan => api('/api/payments/create-order', { method: 'POST', body: JSON.stringify({ plan }) }),
  verify: payload => api('/api/payments/verify', { method: 'POST', body: JSON.stringify(payload) })
};

export const resumeApi = {
  upload: file => { const form = new FormData(); form.append('file', file); return api('/api/resumes/upload', { method: 'POST', body: form }); },
  list: () => api('/api/resumes'),
  get: id => api(`/api/resumes/${id}`),
  review: id => api(`/api/resumes/${id}/review`, { method: 'POST' }),
  remove: id => api(`/api/resumes/${id}`, { method: 'DELETE' })
};

export const jobApi = {
  list: () => api('/api/jobs')
};

export const interviewApi = {
  create: (payload, signal) => api('/api/interviews', { method: 'POST', body: JSON.stringify(payload), signal }),
  start: (id, signal) => api(`/api/interviews/${id}/start`, { method: 'POST', signal }),
  currentQuestion: (id, signal) => api(`/api/interviews/${id}/questions/current`, { signal }),
  answer: (id, payload, signal) => api(`/api/interviews/${id}/answer`, { method: 'POST', body: JSON.stringify(payload), signal }),
  end: (id, signal) => api(`/api/interviews/${id}/end`, { method: 'POST', signal }),
  leave: (id, signal) => api(`/api/interviews/${id}/end?abandon=true`, { method: 'POST', signal }),
  get: (id, signal) => api(`/api/interviews/${id}`, { signal }),
  history: () => api('/api/interviews'),
  feedback: (id, signal) => api(`/api/interviews/${id}/feedback`, { signal }),
  productFeedback: (id, payload) => api(`/api/interviews/${id}/product-feedback`, { method: 'POST', body: JSON.stringify(payload) }),
};

export const analyticsApi = {
  consent: () => api('/api/analytics/consent'),
  setConsent: enabled => api('/api/analytics/consent', { method: 'POST', body: JSON.stringify({ enabled }) }),
  visit: () => api('/api/analytics/visit', { method: 'POST' }),
  setupStarted: () => api('/api/analytics/events', { method: 'POST', body: JSON.stringify({ event_name: 'interview_setup_started' }) }),
};
