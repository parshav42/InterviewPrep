import { api, apiResponse, authApi, getSessionMarker, normalizeApiError } from './js/api.js?v=workspace-22';

const REFRESH_INTERVAL_MS = 15000;
let refreshTimer;
let activeRequest;
let activeController;
let requestSequence = 0;

async function get(path, signal) {
  try {
    return await api(path, { signal });
  } catch (error) {
    if (error.status === 401 || error.status === 403) {
      stopRefresh();
      showAuth(error.message);
    }
    throw error;
  }
}

function showAuth(message = '') {
  document.querySelector('#auth-panel').hidden = false;
  document.querySelector('#dashboard-panel').hidden = true;
  document.querySelector('#auth-error').textContent = message;
  document.querySelector('#admin-verification-link').hidden = message !== 'Verify your email to continue';
  const detail = document.querySelector('#user-detail-panel');
  if (detail) {
    detail.hidden = true;
    detail.replaceChildren();
  }
}

function showDashboard() {
  document.querySelector('#auth-panel').hidden = true;
  document.querySelector('#dashboard-panel').hidden = false;
}

async function load() {
  if (activeRequest) return activeRequest;
  const requestId = ++requestSequence;
  const controller = activeController = new AbortController();
  const error = document.querySelector('#error');
  error.textContent = '';
  activeRequest = (async () => {
    try {
      const [dashboard, usersPage] = await Promise.all([
        get('/api/admin/dashboard', controller.signal),
        get('/api/admin/users?page=1&page_size=100', controller.signal)
      ]);
      if (requestId !== requestSequence) return;
      renderDashboard(dashboard, usersPage.items || [], usersPage.total);
      document.querySelector('#last-updated').textContent = `Last updated ${new Date().toLocaleTimeString()}`;
    } catch (loadError) {
      if (loadError.name !== 'AbortError' && requestId === requestSequence) error.textContent = 'Dashboard data is temporarily unavailable. Please try again.';
    } finally {
      if (requestId === requestSequence) {
        activeRequest = null;
        activeController = null;
      }
    }
  })();
  return activeRequest;
}

function escapeHtml(value) { return String(value ?? '').replace(/[&<>'"]/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' })[character]); }
function formatDate(value) { return value ? new Date(value).toLocaleString() : '—'; }
function emptyRow(columns, message) { return `<tr><td colspan="${columns}" class="muted">${message}</td></tr>`; }
function downloadBlobFile(response, filename) {
  return response.blob().then(blob => {
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename || 'download';
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(objectUrl);
  });
}
async function downloadFile(path, filename) {
  try {
    await downloadBlobFile(await apiResponse(path), filename);
  } catch (error) {
    if (error.status === 401 || error.status === 403) {
      stopRefresh();
      showAuth(error.message);
    }
    document.querySelector('#error').textContent = normalizeApiError(error, 'Download failed.');
  }
}

function downloadAllBundle(userId, filename = 'user_bundle.zip') {
  return downloadFile(`/api/admin/users/${userId}/download-all`, filename);
}

function renderUserDetail(user) {
  const panel = document.getElementById('user-detail-panel') || (() => {
    const block = document.createElement('section');
    block.id = 'user-detail-panel';
    block.style = 'margin-top:20px;';
    const container = document.querySelector('#dashboard-panel');
    if (container) container.appendChild(block);
    return block;
  })();
  const resumeButton = user.resume ? `<button type="button" class="btn btn-primary" data-resume-download="${escapeHtml(user.resume.download_url)}" data-resume-name="${escapeHtml(user.resume.filename || 'resume.pdf')}">Download resume</button>` : '<span class="muted">No resume uploaded</span>';
  const bundleButton = `<button type="button" class="btn btn-secondary" data-download-all="${escapeHtml(user.id)}" data-bundle-name="${escapeHtml((user.full_name || user.email || 'user').replace(/\s+/g, '_') + '_bundle.zip')}">Download all</button>`;
  const mediaMarkup = (user.media || []).length ? user.media.map(media => `
    <div class="card" style="padding:12px 14px; margin-top:10px;">
      <strong>${escapeHtml(media.type || 'Media')}</strong>
      <div class="muted">${escapeHtml(media.filename || 'Capture')}</div>
      <div class="muted">${media.captured_at ? formatDate(media.captured_at) : '—'}</div>
      <div class="muted">${escapeHtml(JSON.stringify(media.metadata || {}))}</div>
      <button type="button" class="btn btn-quiet" data-media-download="${escapeHtml(media.download_url)}" data-media-name="${escapeHtml(media.filename || 'capture')}">Download</button>
    </div>
  `).join('') : '<div class="muted">No captured media metadata yet.</div>';
  const interviewsMarkup = (user.interviews || []).length ? user.interviews.map(interview => `
    <div class="card" style="padding:12px 14px; margin-top:10px;">
      <strong>${escapeHtml(interview.status)}</strong>
      <div class="muted">Score: ${interview.score == null ? '—' : escapeHtml(interview.score)}</div>
      <div class="muted">Started: ${formatDate(interview.created_at)}</div>
      <div class="muted">Duration: ${interview.duration_seconds == null ? '—' : `${interview.duration_seconds} sec`}</div>
      <div class="muted">ID: ${escapeHtml(interview.id)}</div>
    </div>
  `).join('') : '<div class="muted">No interviews yet.</div>';
  panel.innerHTML = `
    <div class="card panel" style="padding:18px;">
      <div class="panel-heading" style="margin-bottom:12px;">
        <h3>${escapeHtml(user.full_name || user.email)}</h3>
        <button type="button" class="btn btn-quiet" id="close-user-detail">Close</button>
      </div>
      <div style="display:flex; gap:12px; align-items:center; margin-bottom:18px;">
        <span style="display:inline-flex;align-items:center;justify-content:center;width:40px;height:40px;border-radius:50%;background:linear-gradient(135deg,#e0e7ff,#c7d2fe);color:#1f2937;font-weight:700;">${escapeHtml(user.avatar_initials || 'U')}</span>
        <div>
          <div class="role">${escapeHtml(user.email)}</div>
          <div class="muted">Role: ${escapeHtml(user.role)} • Joined: ${formatDate(user.created_at)}</div>
        </div>
      </div>
      <div style="display:flex; gap:10px; flex-wrap:wrap; margin-bottom:18px;">${resumeButton}${bundleButton}</div>
      <div style="margin-bottom:18px;">
        <h4>Interview history</h4>
        ${interviewsMarkup}
      </div>
      <div>
        <h4>Captured photo/video metadata</h4>
        ${mediaMarkup}
      </div>
    </div>
  `;
  panel.hidden = false;
  document.getElementById('close-user-detail').addEventListener('click', () => { panel.hidden = true; panel.innerHTML = ''; });
  document.querySelectorAll('[data-resume-download]').forEach(button => {
    button.addEventListener('click', () => {
      const path = button.getAttribute('data-resume-download');
      const filename = button.getAttribute('data-resume-name') || 'resume.pdf';
      downloadFile(path, filename);
    });
  });
  document.querySelectorAll('[data-media-download]').forEach(button => {
    button.addEventListener('click', () => {
      const path = button.getAttribute('data-media-download');
      const filename = button.getAttribute('data-media-name') || 'media';
      downloadFile(path, filename);
    });
  });
  document.querySelectorAll('[data-download-all]').forEach(button => {
    button.addEventListener('click', () => {
      const userId = button.getAttribute('data-download-all');
      const filename = button.getAttribute('data-bundle-name') || 'user_bundle.zip';
      if (userId) downloadAllBundle(userId, filename);
    });
  });
}
async function loadUserDetail(userId) {
  const requestSession = getSessionMarker();
  try {
    const user = await get(`/api/admin/users/${userId}`);
    if (requestSession === getSessionMarker()) renderUserDetail(user);
  } catch (error) {
    const errorNode = document.querySelector('#error');
    if (errorNode) errorNode.textContent = error.message || 'Could not load user profile.';
  }
}
function renderDashboard(dashboard, users, userTotal) {
  const metrics = [['Total users', dashboard.total_users], ['Active users', dashboard.active_users], ['Total resumes', dashboard.total_resumes], ['Total jobs', dashboard.total_jobs], ['Total interviews', dashboard.total_interviews], ['Completed interviews', dashboard.completed_interviews], ['AI requests', dashboard.ai_requests], ['AI failures', dashboard.ai_failures], ['Avg latency', `${dashboard.average_llm_latency_ms} ms`], ['Estimated AI cost', `$${Number(dashboard.estimated_ai_cost).toFixed(2)}`]];
  document.querySelector('#metrics').innerHTML = metrics.map(([label, value]) => `<article class="card stat-card"><div class="stat-top"><span>${label}</span></div><strong class="stat-value">${escapeHtml(value)}</strong></article>`).join('');
  document.querySelector('#user-count').textContent = users.length === userTotal ? `${userTotal} total` : `${users.length} of ${userTotal}`;
  document.querySelector('#users').innerHTML = users.length ? users.map(user => {
    const initials = escapeHtml(user.avatar_initials || (user.full_name || user.email || 'U').slice(0, 2).toUpperCase());
    const resumeName = user.resume_filename ? escapeHtml(user.resume_filename) : 'No resume';
    const resumeLink = user.resume_url ? `<button type="button" class="btn btn-quiet" data-resume-download="${escapeHtml(user.resume_url)}" data-resume-name="${escapeHtml(user.resume_filename || 'resume.pdf')}" title="${resumeName}" style="display:inline-block;margin-top:6px;">${resumeName}</button>` : '<span class="muted" style="display:inline-block;margin-top:6px;">No resume</span>';
    const detailButton = `<button type="button" class="btn btn-secondary" data-user-detail="${escapeHtml(user.id)}" style="margin-left:8px;">View profile</button>`;
    return `<tr><td><div style="display:flex;align-items:center;gap:10px;min-width:220px"><span style="display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;border-radius:50%;background:linear-gradient(135deg,#e0e7ff,#c7d2fe);color:#1f2937;font-weight:700;font-size:12px;">${initials}</span><div><div class="role">${escapeHtml(user.full_name || 'Unknown user')}</div>${resumeLink}</div></div></td><td class="muted">${escapeHtml(user.email)}</td><td class="muted">${formatDate(user.created_at)}</td><td>${escapeHtml(user.role)}</td><td><span class="status">${user.is_active ? 'Active' : 'Inactive'}</span></td><td>${detailButton}</td></tr>`;
  }).join('') : emptyRow(6, 'No users yet.');
  document.querySelectorAll('[data-resume-download]').forEach(button => {
    button.addEventListener('click', () => {
      const path = button.getAttribute('data-resume-download');
      const filename = button.getAttribute('data-resume-name') || 'resume.pdf';
      downloadFile(path, filename);
    });
  });
  document.querySelectorAll('[data-user-detail]').forEach(button => {
    button.addEventListener('click', () => {
      const userId = button.getAttribute('data-user-detail');
      if (userId) loadUserDetail(userId);
    });
  });
  const interviews = dashboard.recent_interviews || [];
  document.querySelector('#interview-count').textContent = `${dashboard.total_interviews} total`;
  document.querySelector('#interviews').innerHTML = interviews.length ? interviews.map(interview => `<tr><td class="role">${escapeHtml(interview.id)}</td><td class="muted">${escapeHtml(interview.user_id)}</td><td class="muted">${formatDate(interview.created_at)}</td><td><span class="status">${escapeHtml(interview.status)}</span></td><td>${interview.score == null ? '—' : escapeHtml(interview.score)}</td></tr>`).join('') : emptyRow(5, 'No interviews yet.');
}

const productForm = document.querySelector('#product-filter');
const isoDay = date => date.toISOString().slice(0, 10);
productForm.elements.end.value = isoDay(new Date());
productForm.elements.start.value = isoDay(new Date(Date.now() - 29 * 86400000));
let productController;

function productQuery() {
  return new URLSearchParams(new FormData(productForm)).toString();
}

async function loadProduct() {
  productController?.abort();
  const controller = productController = new AbortController();
  const { signal } = controller;
  const status = document.querySelector('#product-error');
  const query = productQuery();
  status.textContent = 'Loading product analytics…';
  try {
    const [report, feedback] = await Promise.all([
      get(`/api/admin/product-analytics?${query}`, signal),
      get(`/api/admin/product-feedback?${query}`, signal),
    ]);
    if (signal.aborted) return;
    renderProduct(report, feedback);
    status.textContent = report.cost_rates_configured ? 'Estimates use the configured provider rates.' : 'Set provider rates to estimate operating costs.';
  } catch (error) {
    if (!signal.aborted) status.textContent = normalizeApiError(error);
  }
}

function renderProduct(report, feedback) {
  const metrics = report.metrics;
  const rate = value => value == null ? '—' : `${value}%`;
  const metricRows = [
    ['Total visits', metrics.total_visits], ['Unique visitors', metrics.unique_visitors],
    ['Daily active users', metrics.daily_active_users], ['Weekly active users', metrics.weekly_active_users],
    ['Monthly active users', metrics.monthly_active_users], ['Guest accounts', metrics.guest_accounts],
    ['Registered accounts', metrics.registered_accounts], ['New registrations', metrics.new_registrations],
    ['Guest sessions created (opt-in)', metrics.guest_sessions_created], ['Guest conversion', rate(metrics.guest_conversion_rate)],
    ['Interviews started', metrics.interviews_started], ['Interviews completed', metrics.interviews_completed],
    ['Interviews abandoned', metrics.interviews_abandoned], ['Abandonment rate', rate(metrics.abandonment_rate)],
    ['Average interview duration', metrics.average_interview_seconds == null ? '—' : `${(metrics.average_interview_seconds / 60).toFixed(1)} min`],
    ['STT failure rate', rate(metrics.stt_failure_rate)], ['TTS failure rate', rate(metrics.tts_failure_rate)],
    ['Feedback generation success', rate(metrics.feedback_success_rate)],
    ['Average satisfaction', metrics.average_satisfaction == null ? '—' : `${metrics.average_satisfaction} / 5`],
    ['Feedback responses', metrics.satisfaction_responses],
    ['Average voice quality', metrics.average_voice_quality == null ? '—' : `${metrics.average_voice_quality} / 5`],
    ['Average interviewer quality', metrics.average_interviewer_quality == null ? '—' : `${metrics.average_interviewer_quality} / 5`],
    ['Satisfaction distribution', Object.entries(report.satisfaction_distribution).map(([rating, count]) => `${rating}★ ${count}`).join(' · ')],
  ];
  document.querySelector('#product-metrics').innerHTML = metricRows.map(([label, value]) => (
    `<div><dt>${label}</dt><dd>${escapeHtml(value)}</dd></div>`
  )).join('');
  document.querySelector('#product-roles').innerHTML = report.roles.map(row => (
    `<tr><td>${escapeHtml(row.role)}</td><td>${escapeHtml(row.starts)}</td></tr>`
  )).join('') || emptyRow(2, 'No interview starts in this range.');
  document.querySelector('#product-usage').innerHTML = report.daily_usage.map(row => (
    `<tr><td>${escapeHtml(row.date)}</td><td>${escapeHtml(row.requests)}</td><td>${escapeHtml(row.failures)}</td><td>${report.cost_rates_configured ? Number(row.estimated_cost_usd).toFixed(4) : '—'}</td></tr>`
  )).join('') || emptyRow(4, 'No provider usage in this range.');
  document.querySelector('#product-feedback').innerHTML = feedback.map(item => (
    `<tr><td>${formatDate(item.created_at)}</td><td>${escapeHtml(item.satisfaction)}</td><td>${escapeHtml(item.voice_quality ?? '—')}</td><td>${escapeHtml(item.interviewer_quality ?? '—')}</td><td>${escapeHtml(item.problems.join(', ') || '—')}</td><td>${escapeHtml(item.suggestions || '—')}</td><td>${escapeHtml(item.contact_email || '—')}</td></tr>`
  )).join('') || emptyRow(7, 'No feedback in this range.');
}

productForm.addEventListener('submit', event => {
  event.preventDefault();
  loadProduct();
});
document.querySelector('#product-export').addEventListener('click', () => {
  if (productForm.reportValidity()) downloadFile(`/api/admin/product-analytics.csv?${productQuery()}`, 'interviewai-product-analytics.csv');
});

function startRefresh() { clearInterval(refreshTimer); refreshTimer = setInterval(load, REFRESH_INTERVAL_MS); }
function stopRefresh() {
  clearInterval(refreshTimer);
  refreshTimer = undefined;
  requestSequence += 1;
  activeController?.abort();
  productController?.abort();
  activeController = null;
  activeRequest = null;
}

async function openAdminSession(session) {
  const securityLink = document.querySelector('#admin-security-link');
  securityLink.hidden = true;
  if (session.user.role !== 'ADMIN') {
    showAuth('Admin access required.');
    return;
  }
  if (session.admin_mfa_required && !session.user.totp_enabled) {
    showAuth('Set up an authenticator before opening the admin dashboard.');
    securityLink.hidden = false;
    return;
  }
  showDashboard();
  startRefresh();
  await Promise.all([load(), loadProduct()]);
}

document.querySelector('#admin-login-form').addEventListener('submit', async event => {
  event.preventDefault();
  const button = document.querySelector('#admin-login');
  const error = document.querySelector('#auth-error');
  const code = document.querySelector('#admin-code');
  const verificationLink = document.querySelector('#admin-verification-link');
  verificationLink.hidden = true;
  error.textContent = '';
  button.disabled = true;
  try {
    const session = await authApi.login({
      email: document.querySelector('#admin-email').value,
      password: document.querySelector('#admin-password').value,
      ...(code.value ? { code: code.value } : {}),
    });
    document.querySelector('#admin-password').value = '';
    code.value = '';
    code.required = false;
    document.querySelector('#admin-mfa-field').hidden = true;
    await openAdminSession(session);
  } catch (loginError) {
    error.textContent = normalizeApiError(loginError);
    verificationLink.hidden = loginError.detail !== 'Verify your email to continue';
    if (loginError.detail === 'Enter your authenticator code') {
      document.querySelector('#admin-mfa-field').hidden = false;
      code.required = true;
      code.focus();
    }
  } finally {
    button.disabled = false;
  }
});

document.querySelector('#refresh').addEventListener('click', () => Promise.all([load(), loadProduct()]));
document.querySelector('#admin-logout').addEventListener('click', async () => {
  try {
    await authApi.logout();
    stopRefresh();
    showAuth();
  } catch (error) {
    document.querySelector('#error').textContent = normalizeApiError(error);
  }
});
window.addEventListener('interviewai:session-expired', () => {
  stopRefresh();
  showAuth('Sign in to continue.');
});
authApi.session().then(openAdminSession).catch(error => showAuth(error.status === 401 ? '' : normalizeApiError(error)));
