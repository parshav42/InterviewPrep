import { analyticsApi, authApi, getSessionMarker, interviewApi, jobApi, normalizeApiError, paymentApi, resumeApi, userApi, voiceApi } from './api.js?v=workspace-22';
import { bindEmailCodeDigits, emailCodeMarkup } from './emailVerification.js';
import { useTabTitleAnimation } from './useTabTitleAnimation.mjs?v=2';
import { BrowserSpeechToTextProvider, BrowserTextToSpeechProvider, ListeningAcknowledgments, RecordedSpeechProvider, requestInterviewCamera, requestInterviewMicrophone, stopInterviewMedia } from './voice.js?v=workspace-26';

const app = document.querySelector('#app');
const toastRegion = document.querySelector('#toast-region');
const DEFAULT_ANSWER_SILENCE_MS = 1850;
const TRANSCRIPTION_TIMEOUT_MS = 29000;
const LONG_TRANSCRIPTION_TIMEOUT_MS = 60000;
const VOICE_SILENCE_TIMEOUT_MS = 30000;
const INTERVIEW_REQUEST_TIMEOUT_MS = 6500;
const FEEDBACK_POLL_TIMEOUT_MS = 60000;
const INTERVIEWER_NAME = 'Satish Khoche';
const INTERVIEW_LANGUAGES = { en: 'English', hi: 'Hindi (हिन्दी)' };
const resumeReviewPolls = new Set();
let interviewerVoicesRequest;

const icons = {
  arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m9 18 6-6-6-6"/></svg>',
  upload: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 16V4m0 0L8 8m4-4 4 4M5 14v5h14v-5"/></svg>',
  file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 3H6v18h12V7l-4-4Z"/><path d="M14 3v4h4"/></svg>',
  mic: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="8" y="3" width="8" height="12" rx="4"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M9 21h6"/></svg>',
  video: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="6" width="13" height="12" rx="2"/><path d="m16 10 5-3v10l-5-3"/></svg>',
  speaker: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 10v4h4l5 4V6l-5 4H4ZM17 9a4 4 0 0 1 0 6M19 6a8 8 0 0 1 0 12"/></svg>',
  settings: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z"/><path d="m19.4 15 .1.1-1.7 2.9-.2-.1a2 2 0 0 0-2.2.1l-.1.1a2 2 0 0 0-.9 1.8v.2h-3.4v-.2a2 2 0 0 0-1-1.8l-.1-.1a2 2 0 0 0-2.2-.1l-.2.1-1.7-2.9.1-.1a2 2 0 0 0 .3-2.2v-.2a2 2 0 0 0-1.8-1h-.2V8.2h.2a2 2 0 0 0 1.8-1l.1-.2a2 2 0 0 0-.3-2.2l-.1-.1 1.7-2.9.2.1a2 2 0 0 0 2.2-.1l.1-.1a2 2 0 0 0 1-1.8v-.2h3.4v.2a2 2 0 0 0 .9 1.8l.1.1a2 2 0 0 0 2.2.1l.2-.1 1.7 2.9-.1.1a2 2 0 0 0-.3 2.2v.2a2 2 0 0 0 1.8 1h.2v3.4h-.2a2 2 0 0 0-1.8 1l-.1.2a2 2 0 0 0 .3 2.2Z"/></svg>',
  spark: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3ZM19 16l.7 2.3L22 19l-2.3.7L19 22l-.7-2.3L16 19l2.3-.7L19 16Z"/></svg>',
  home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><rect x="14" y="14" width="7" height="7" rx="1.4"/></svg>',
  history: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 1 2.6 6.4M3 12V6m0 6h6m3-5v5l3 2"/></svg>',
  target: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/></svg>',
  chart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v17h18M7 15l4-4 4 2 5-6m-4 0h4v4"/></svg>',
  job: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V4h8v3m-13 5h18m-11 0v2h4v-2"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 4 4L19 6"/></svg>',
  star: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><path d="m12 2.5 2.9 6 6.6 1-4.8 4.7 1.1 6.6L12 17.7l-5.8 3.1 1.1-6.6-4.8-4.7 6.6-1Z"/></svg>',
  clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  keyboard: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.1m4.9 0h.1m4.9 0h.1M8 14h8"/></svg>',
  play: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M8 5v14l11-7Z"/></svg>',
  back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m13 6-6 6 6 6m-6-6h13"/></svg>',
  shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 4 6v5c0 5 4 8 8 10 4-2 8-5 8-10V6Z"/><path d="m9 12 2 2 4-4"/></svg>',
  close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="m6 6 12 12M6 18 18 6"/></svg>',
};
const state = { view: 'auth', authMode: 'login', user: null, creditBalance: null, resumes: [], jobs: [], interviews: [], resume: null, resumeError: null, resumeUploading: false, resumeReplacing: false, jobDescription: '', type: 'Mixed Interview', difficulty: 'Intermediate', duration: '30 min', timer: 1722, question: 1, recording: false, cameraStatus: 'CAMERA_OFF', microphoneStatus: 'MIC_OFF', speaker: true, interviewState: 'IDLE', mediaStream: null, microphoneStream: null, speechRecognition: null, textToSpeech: null, transcript: '', answerStartedAt: 0, silenceTimer: null, processingAnswer: false, sttFallback: false };

function openDialog(id, title, body, actions) {
  const existing = document.getElementById(id);
  if (existing) return existing;
  const dialog = document.createElement('dialog');
  dialog.id = id;
  dialog.className = 'modal';
  dialog.setAttribute('aria-labelledby', `${id}-title`);
  dialog.innerHTML = `<h2 id="${id}-title">${title}</h2>${body}<div class="modal-actions">${actions}</div>`;
  dialog.addEventListener('close', () => dialog.remove(), { once: true });
  dialog.querySelector('[data-close-dialog]')?.addEventListener('click', () => dialog.close());
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

function openBuyPanel() {
  if (state.user?.is_guest) return openGuestConversion();
  if (document.querySelector('#buy-panel')) return;
  const panel = openDialog('buy-panel', 'Interview credits', `
    <p class="subtle">Choose how many practice interviews you need.</p>
    <div class="plan-options">
      <button type="button" data-plan="starter" class="btn btn-secondary plan-option"><span>1 interview</span><strong>₹49</strong></button>
      <button type="button" data-plan="pro" class="btn btn-secondary plan-option"><span>10 interviews</span><strong>₹499</strong></button>
    </div>`, '<button class="btn btn-quiet" type="button" data-close-dialog autofocus>Close</button>');
  panel.querySelectorAll('[data-plan]').forEach(button => button.addEventListener('click', () => {
    panel.close();
    purchasePlan(button.dataset.plan);
  }));
}

function escapeHtml(value) {
  const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return String(value ?? '').replace(/[&<>"']/g, character => entities[character]);
}
function showToast(title, detail = '') { const toast = document.createElement('div'); toast.className = 'toast'; toast.innerHTML = `<strong>${escapeHtml(title)}</strong><span>${escapeHtml(detail)}</span>`; toastRegion.append(toast); setTimeout(() => toast.remove(), 3400); }
function icon(name) { return icons[name]?.replace('<svg ', '<svg aria-hidden="true" focusable="false" ') || ''; }
function formatTime(seconds) { return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`; }
function userInitials() { return (state.user?.full_name || 'User').split(/\s+/).map(part => part[0]).join('').slice(0, 2).toUpperCase(); }
function creditLabel(balance) { return `${balance} ${balance === 1 ? 'credit' : 'credits'}`; }
function creditsMarkup() {
  const count = state.creditBalance;
  return `<button class="credit-button" type="button" data-buy aria-label="Interview credits and plans">
    ${icon('spark')}<span data-credit-balance>${count == null ? 'Credits' : creditLabel(count)}</span>
  </button>`;
}
function brand(interactive = false, dark = false) {
  const file = dark ? 'logo-dark.svg' : 'logo.svg';
  const wordmark = `<img class="brand-wordmark" src="/css/artwork/${file}" width="286" height="64" alt="${interactive ? '' : 'InterviewAI'}">`;
  return interactive ? `<button type="button" class="brand" data-view="dashboard" aria-label="InterviewAI home">${wordmark}</button>` : `<span class="brand">${wordmark}</span>`;
}
const navigation = [
  { view: 'dashboard', label: 'Overview', glyph: 'home' },
  { view: 'resume', label: 'Practice', glyph: 'mic' },
  { view: 'history', label: 'History', glyph: 'history' },
  { view: 'resume-review', label: 'Resume review', glyph: 'spark' },
  { view: 'profile', label: 'Settings', glyph: 'settings' },
];
function workspaceNav() {
  const active = ['resume', 'setup'].includes(state.view) ? 'resume' : state.view === 'results' ? 'history' : state.view;
  return `<aside class="sidebar">
    <div class="sidebar-brand">${brand(true)}</div>
    <nav class="navigation" aria-label="Workspace">
      ${navigation.map(({ view, label, glyph }) => `<button type="button" data-view="${view}" class="nav-link" ${active === view ? 'aria-current="page"' : ''}>${icon(glyph)}<span>${label}</span></button>`).join('')}
    </nav>
    <div class="sidebar-footer">
      <button type="button" class="account-item" data-view="profile" aria-label="Open account settings">
        <span class="account-avatar">${escapeHtml(userInitials())}</span>
        <span class="account-details"><strong>${escapeHtml(state.user?.full_name || 'Your account')}</strong><small>Account settings</small></span>
        ${icon('arrow')}
      </button>
    </div>
  </aside>`;
}
function workspaceHeader() {
  const current = { dashboard: 'Overview', resume: 'Practice', setup: 'Practice', history: 'History', 'resume-review': 'Resume review', profile: 'Settings', results: 'Interview feedback' }[state.view];
  return `<header class="topbar">
    <div class="topbar-brand">${brand(true)}</div>
    <div class="breadcrumb"><span>Workspace</span>${icon('arrow')}<strong>${current}</strong></div>
    <div class="topbar-actions">${creditsMarkup()}</div>
  </header>`;
}
function resetUserState() { cleanupRealtimeInterview(); Object.assign(state, { view: 'auth', authMode: 'login', authSession: null, authMessage: '', emailActionToken: null, emailVerification: null, user: null, creditBalance: null, resumes: [], jobs: [], interviews: [], resume: null, resumeError: null, resumeUploading: false, resumeReplacing: false, jobDescription: '', interviewId: null, currentQuestionId: null, remoteQuestion: null, transcript: '', interviewDraft: null, interviewState: 'IDLE' }); }
async function logout() {
  try {
    await authApi.logout();
    resetUserState();
    window.history.replaceState({}, '', '#login');
    render();
  } catch (error) {
    showToast('Could not sign out', normalizeApiError(error));
  }
}
function updateCreditBalance(credits) {
  const balance = Number(credits.balance_interviews ?? credits.balance_minutes ?? 0);
  state.creditBalance = balance;
  document.querySelectorAll('[data-credit-balance]').forEach(element => {
    element.textContent = creditLabel(balance);
  });
}

async function refreshCredits() {
  const token = getSessionMarker();
  try {
    const credits = await userApi.credits();
    if (token && token === getSessionMarker()) updateCreditBalance(credits);
  } catch (error) {
    console.error('refreshCredits failed', error);
  }
}
let checkoutScript;
function loadCheckout() {
  if (typeof window.Razorpay === 'function') return Promise.resolve();
  if (!checkoutScript) {
    checkoutScript = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      const fail = () => {
        clearTimeout(timeout);
        script.remove();
        reject(new Error('Payment checkout is unavailable. Try again shortly.'));
      };
      const timeout = setTimeout(fail, 15000);
      script.src = 'https://checkout.razorpay.com/v1/checkout.js';
      script.onload = () => {
        clearTimeout(timeout);
        if (typeof window.Razorpay === 'function') resolve();
        else fail();
      };
      script.onerror = fail;
      document.head.append(script);
    }).catch(error => {
      checkoutScript = null;
      throw error;
    });
  }
  return checkoutScript;
}
async function purchasePlan(plan) {
  try {
    await loadCheckout();
    const response = await paymentApi.createOrder(plan);
    const checkout = new window.Razorpay({
      key: response.key_id,
      amount: response.amount_paise,
      currency: 'INR',
      order_id: response.order_id,
      name: 'InterviewAI',
      description: plan === 'pro' ? 'Pro - 10 interviews' : 'Starter - 1 interview',
      handler: async result => {
        try {
          await paymentApi.verify({
            razorpay_order_id: result.razorpay_order_id,
            razorpay_payment_id: result.razorpay_payment_id,
            razorpay_signature: result.razorpay_signature
          });
          await refreshCredits();
          showToast('Payment successful. Credits added.');
        } catch (error) {
          showToast('Payment verification failed', normalizeApiError(error));
        }
      },
      modal: { ondismiss: () => showToast('Payment cancelled') },
      theme: { color: '#6238d8' }
    });
    checkout.open();
  } catch (error) {
    showToast('Could not create payment order', normalizeApiError(error));
  }
}
function shell(content, immersive = false) {
  app.innerHTML = immersive ? content : `
    <div class="workspace-shell">
      ${workspaceNav()}
      <div class="workspace-body">${workspaceHeader()}${content}</div>
    </div>`;
  bindEvents();
}
function pageHeading(title, subtitle, action = '') {
  return `<header class="page-heading"><div><h1>${title}</h1>${subtitle ? `<p class="subtle">${subtitle}</p>` : ''}</div>${action}</header>`;
}
function waveMarkup() {
  return '<span class="signal-bars" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>';
}
function orbitArtwork(className = '') {
  return `<div class="orbit-art ${className}" aria-hidden="true">
    <div class="orbit-field"><span class="orbit-path"></span><span class="orbit-path"></span><span class="orbit-path"></span><div class="orbit-core">${waveMarkup()}</div></div>
  </div>`;
}
function practiceFrame(step, title, subtitle, content, aside) {
  return `<main class="page practice-page">
    ${pageHeading(title, subtitle)}
    <ol class="practice-steps" aria-label="Interview setup">
      <li ${step === 1 ? 'aria-current="step"' : 'class="step-complete"'}>${step === 1 ? '<span>1</span> Resume' : `<button type="button" data-view="resume"><span>${icon('check')}</span> Resume</button>`}</li>
      <li ${step === 2 ? 'aria-current="step"' : ''}><span>2</span> Interview setup</li>
    </ol>
    <div class="practice-layout">
      <section class="card form-card">${content}</section>
      <aside class="card practice-aside">${aside}</aside>
    </div>
  </main>`;
}
function getLatestResume() { return state.resume || state.resumes[0] || null; }
function canContinueToSetup() {
  return Boolean(getLatestResume()?.id && !state.resumeReplacing && !state.resumeUploading);
}
function resumeReviewMarkup(resume) {
  const parsed = resume?.parsed_profile_json || resume?.parsed || {};
  const suggestions = Array.isArray(parsed.resume_improvements) ? parsed.resume_improvements : [];
  const list = suggestions.length
    ? `<ul class="resume-review-list">${suggestions.map(suggestion => `<li>${escapeHtml(suggestion)}</li>`).join('')}</ul>`
    : '';
  if (parsed.resume_review_status === 'processing') {
    return `<p class="thinking" role="status">${list ? 'Basic suggestions are ready. ' : ''}Your AI review is in progress… <i></i><i></i><i></i></p>${list}`;
  }
  if (parsed.resume_review_status === 'basic') {
    return `<p class="muted">Basic suggestions from your extracted resume.</p>${list}
      <button class="btn btn-secondary" type="button" data-retry-resume-review>Retry AI review</button>`;
  }
  if (parsed.resume_review_status === 'unavailable') {
    return '<p class="muted" role="status">Upload a readable copy of your resume to get suggestions.</p>';
  }
  return list || '<p class="muted">Suggestions for this resume will appear here.</p>';
}
function currentReviewPanel(resumeId) {
  const panel = document.querySelector('#resume-review');
  return panel?.dataset.resumeId === resumeId ? panel : null;
}
function saveResumeReview(updated) {
  const { extracted_text, ...metadata } = updated;
  state.resumes = state.resumes.map(item => item.id === updated.id ? { ...item, ...metadata } : item);
  if (getLatestResume()?.id === updated.id) state.resume = { ...getLatestResume(), ...updated };
  const panel = currentReviewPanel(updated.id);
  if (panel) panel.innerHTML = resumeReviewMarkup(updated);
}
async function retryResumeReview(button) {
  const id = button.closest('#resume-review').dataset.resumeId;
  const token = getSessionMarker();
  button.disabled = true;
  try {
    const updated = await resumeApi.review(id);
    if (token !== getSessionMarker()) return;
    saveResumeReview(updated);
    watchResumeReview(id);
  } catch (error) {
    if (token === getSessionMarker()) showToast('Could not retry resume review', normalizeApiError(error));
  } finally {
    button.disabled = false;
  }
}
async function watchResumeReview(resumeId) {
  if (resumeReviewPolls.has(resumeId)) return;
  const selected = state.resume?.id === resumeId ? state.resume : state.resumes.find(item => item.id === resumeId);
  const initialProfile = selected?.parsed_profile_json || selected?.parsed || {};
  if (initialProfile.resume_review_status !== 'processing') return;

  resumeReviewPolls.add(resumeId);
  const token = getSessionMarker();
  try {
    for (let attempt = 0; attempt < 120; attempt += 1) {
      await new Promise(resolve => window.setTimeout(resolve, 3000));
      if (token !== getSessionMarker() || !currentReviewPanel(resumeId)) return;
      let updated;
      try {
        updated = await resumeApi.get(resumeId);
      } catch (error) {
        if (error instanceof TypeError || error.status === 429 || error.status >= 500) continue;
        throw error;
      }
      if (token !== getSessionMarker()) return;
      saveResumeReview(updated);
      const review = updated.parsed_profile_json || updated.parsed || {};
      if (review.resume_review_status !== 'processing') return;
    }
    const status = currentReviewPanel(resumeId)?.querySelector('[role="status"]');
    if (status) status.textContent = 'This review is taking longer than usual. Reopen this page to check again.';
  } catch (error) {
    const status = currentReviewPanel(resumeId)?.querySelector('[role="status"]');
    if (status && token === getSessionMarker()) {
      status.textContent = normalizeApiError(error, 'Could not load your resume review. Reopen this page to try again.');
    }
  } finally {
    resumeReviewPolls.delete(resumeId);
  }
}
function syncJobSetupValidation() {
  const button = document.querySelector('#prepare-interview');
  const helper = document.querySelector('#job-title-help');
  if (button) {
    button.disabled = !state.user?.target_role || state.preparingInterview;
    button.innerHTML = state.preparingInterview ? 'Joining interview…' : `Start interview ${icon('arrow')}`;
  }
  if (helper) helper.textContent = state.user?.target_role ? '' : 'Set your target role to start.';
}

function editTargetRole() {
  if (document.querySelector('#target-role-dialog')) return;
  const savedRole = state.user?.target_role || '';
  const dialog = openDialog('target-role-dialog', savedRole ? 'Change target role' : 'Set your target role', `
    <p class="subtle">New interviews will use this role to personalize questions and feedback.</p>
    <form class="role-form" id="target-role-form">
      <div class="field">
        <label for="target-role">Job title</label>
        <input id="target-role" name="target_role" value="${escapeHtml(savedRole)}" placeholder="e.g. Backend Engineer" maxlength="180" required autofocus>
        <p class="form-error" role="alert"></p>
      </div>
    </form>`,
    '<button class="btn btn-secondary" type="button" data-close-dialog>Cancel</button><button class="btn btn-primary" type="submit" form="target-role-form">Save role</button>',
  );
  const form = dialog.querySelector('#target-role-form');
  const input = dialog.querySelector('#target-role');
  const error = dialog.querySelector('.form-error');
  const submit = dialog.querySelector('[type="submit"]');
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const role = input.value.trim();
    if (submit.disabled) return;
    if (!role) {
      error.textContent = 'Enter the job title you want to practice for.';
      input.focus();
      return;
    }
    submit.disabled = true;
    error.textContent = '';
    const token = getSessionMarker();
    try {
      const user = await userApi.saveTargetRole(role);
      if (token !== getSessionMarker()) return;
      if (state.user?.target_role !== user.target_role) state.jobDescription = '';
      state.user = user;
      if (dialog.open) dialog.close();
      render();
    } catch (requestError) {
      error.textContent = normalizeApiError(requestError);
    } finally {
      submit.disabled = false;
    }
  });
}

function resume() {
  const saved = getLatestResume();
  const selected = state.resumeReplacing || state.resumeUploading ? null : saved;
  const body = selected ? `
    <div class="file-card">
      <span class="file-icon">${icon('file')}</span>
      <div class="file-meta">
        <strong>${escapeHtml(selected.original_filename)}</strong>
        <span>${(selected.file_size / 1024 / 1024).toFixed(2)} MB</span>
      </div>
      <button class="btn btn-secondary" id="change-resume" type="button">Change</button>
    </div>
    <div class="extracted" id="resume-text-panel">
      <h3 id="resume-text-label">Extracted resume text</h3>
      <p class="muted">We use this text to personalize your interview questions.</p>
      <div id="resume-text-content"></div>
      <section class="resume-review" aria-labelledby="resume-review-title">
        <h3 id="resume-review-title">A friendly resume review</h3>
        <p class="muted">A few practical ideas to help your experience stand out.</p>
        <div id="resume-review" data-resume-id="${escapeHtml(selected.id)}" aria-live="polite">${resumeReviewMarkup(selected)}</div>
      </section>
    </div>` : `
    <div class="upload-zone" id="upload-zone">
      <div class="upload-icon">${icon('upload')}</div>
      <h3>Drag &amp; drop your resume here</h3>
      <button class="btn btn-secondary" id="browse-resume" type="button" ${state.resumeUploading ? 'disabled' : ''}>Browse files</button>
      <input id="resume-input" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document">
      <p class="upload-help">PDF or DOCX · Maximum 10 MB</p>
    </div>`;
  const status = state.resumeUploading
    ? '<p class="thinking" role="status">Extracting resume text… <i></i><i></i><i></i></p>'
    : state.resumeError ? `<p class="resume-error" role="alert">${escapeHtml(state.resumeError)}</p>` : '';
  shell(practiceFrame(1, 'Add your resume', 'We’ll use your experience to personalize the interview.', `
    <h2>Resume</h2>
    <div id="resume-result">${body}${status}</div>
    <div class="form-actions">
      ${state.resumeReplacing && saved ? `<button class="btn btn-secondary" id="use-saved-resume" type="button" ${state.resumeUploading ? 'disabled' : ''}>Use saved resume</button>` : ''}
      <button class="btn btn-primary" data-view="setup" ${canContinueToSetup() ? '' : 'disabled'}>Continue to job setup ${icon('arrow')}</button>
    </div>`, `
    <span class="tile-icon">${icon('file')}</span>
    <h2>After you upload</h2>
    <p class="subtle">Review the extracted text and get suggestions for your resume. Then choose an interview format.</p>
    <div class="aside-note">${icon('shield')} <span>Your resume is saved to your account.</span></div>`));
  if (selected) {
    showResumeText(selected);
    watchResumeReview(selected.id);
  }
}

async function showResumeText(selected) {
  const content = document.querySelector('#resume-text-content');
  const token = getSessionMarker();
  if (selected.extracted_text === undefined) {
    content.textContent = 'Loading extracted text…';
    try {
      selected = await resumeApi.get(selected.id);
      if (!content.isConnected || token !== getSessionMarker()) return;
      state.resume = selected;
    } catch (error) {
      if (content.isConnected) content.textContent = normalizeApiError(error, 'Could not load the extracted text.');
      return;
    }
  }
  if (!selected.extracted_text) {
    content.textContent = 'This saved resume has no extracted text. Upload a readable copy to personalize your questions.';
    return;
  }
  const preview = document.createElement('div');
  preview.className = 'resume-text';
  preview.tabIndex = 0;
  preview.setAttribute('role', 'region');
  preview.setAttribute('aria-labelledby', 'resume-text-label');
  preview.textContent = selected.extracted_text;
  content.replaceChildren(preview);
}
const interviewTypes = [
  ['Technical Interview', 'Technical', 'Tools and problem solving', 'target'],
  ['HR Interview', 'HR', 'Motivation and role fit', 'job'],
  ['Behavioral Interview', 'Behavioral', 'Examples from your experience', 'history'],
  ['Mixed Interview', 'Mixed', 'Technical and behavioral', 'spark'],
];
function setup() {
  const selection = (field, values) => values.map(value => `<button type="button" class="option" data-option="${field}" data-value="${value}" aria-pressed="${state[field] === value}">${value}</button>`).join('');
  const role = state.user?.target_role;
  const cap = state.authSession?.guest_max_interview_minutes;
  const durations = state.user?.is_guest && cap
    ? [...new Set([5, 10, 15, 30, 45, 60, cap])].filter(value => value <= cap).sort((a, b) => a - b)
    : [15, 30, 45, 60];
  if (!durations.includes(Number.parseInt(state.duration, 10))) state.duration = `${durations.includes(30) ? 30 : durations.at(-1)} min`;
  shell(practiceFrame(2, 'Set up your interview', 'Choose the format, language, difficulty, and duration.', `
    <form id="interview-setup">
      <h2>Target role</h2>
      <div class="saved-role">
        <strong>${role ? escapeHtml(role) : 'No target role saved'}</strong>
        <button class="btn btn-quiet" type="button" data-edit-role>${role ? 'Change role' : 'Set role'}</button>
      </div>
      <p id="job-title-help" class="muted field-help"></p>
      <div class="field">
        <label for="description">Job description <span class="muted">Optional</span></label>
        <textarea id="description" maxlength="30000" rows="4" placeholder="Paste the job description to tailor the questions">${escapeHtml(state.jobDescription)}</textarea>
      </div>
      <fieldset class="field">
        <legend>Interview type</legend>
        <div class="interview-types">${interviewTypes.map(([value, label, detail, glyph]) => `
          <button type="button" class="option type-option" data-option="type" data-value="${value}" aria-pressed="${state.type === value}">
            ${icon(glyph)}<span><strong>${label}</strong><small>${detail}</small></span>
          </button>`).join('')}</div>
      </fieldset>
      <fieldset class="field">
        <legend>Spoken language</legend>
        <div class="option-grid">${Object.entries(INTERVIEW_LANGUAGES).map(([code, label]) => `
          <button type="button" class="option" data-option="language" data-value="${code}" aria-pressed="${(state.language || 'en') === code}">${label}</button>`).join('')}</div>
      </fieldset>
      <div class="form-row">
        <fieldset class="field"><legend>Difficulty</legend><div class="option-grid">${selection('difficulty', ['Beginner', 'Intermediate', 'Advanced'])}</div></fieldset>
        <fieldset class="field"><legend>Duration</legend><div class="option-grid">${selection('duration', durations.map(value => `${value} min`))}</div></fieldset>
      </div>
      <div class="form-actions">
        <button class="btn btn-quiet" type="button" data-view="resume">${icon('back')} Back</button>
        <button class="btn btn-primary" id="prepare-interview" type="submit">Start interview ${icon('arrow')}</button>
      </div>
    </form>`, `
    <span class="tile-icon">${icon('mic')}</span>
    <h2>Session details</h2>
    <dl class="session-details">
      <div><dt>Target role</dt><dd>${escapeHtml(role || 'Not set')}</dd></div>
      <div><dt>Resume</dt><dd>${escapeHtml(getLatestResume()?.original_filename || 'No resume selected')}</dd></div>
      <div><dt>Format</dt><dd>${escapeHtml(state.type)}</dd></div>
      <div><dt>Language</dt><dd>${INTERVIEW_LANGUAGES[state.language || 'en']}</dd></div>
      <div><dt>Interviewer voice</dt><dd id="interviewer-voice" aria-live="polite">Checking…</dd></div>
      <div><dt>Difficulty</dt><dd>${escapeHtml(state.difficulty)}</dd></div>
      <div><dt>Duration</dt><dd>${escapeHtml(state.duration)}</dd></div>
    </dl>
    <div class="aside-note">${icon('keyboard')} <span>Answer by speaking. A code editor opens for coding questions, and typing is available if your microphone is unavailable.</span></div>`));
}

async function showInterviewerVoice(element, interviewType) {
  interviewerVoicesRequest ||= voiceApi.settings({ signal: AbortSignal.timeout?.(5000) });
  try {
    const { interviewer_voices: voices = [] } = await interviewerVoicesRequest;
    const voice = voices.find(option => option.interview_type === interviewType);
    element.textContent = voice?.available ? voice.name : `${INTERVIEWER_NAME} (default)`;
  } catch {
    interviewerVoicesRequest = null;
    element.textContent = 'Couldn’t check voice';
  }
}

async function startGuest(button) {
  button.disabled = true;
  const error = document.querySelector('#auth-error');
  error.textContent = '';
  try {
    const session = await authApi.guest();
    if (session.verification_required) {
      beginEmailVerification(session.user.email);
      return;
    }
    applySession(session);
    state.view = session.user.is_guest ? 'resume' : 'dashboard';
    window.history.replaceState({}, '', window.location.pathname);
    render();
    await loadUserData();
  } catch (failure) {
    error.textContent = normalizeApiError(failure);
  } finally {
    button.disabled = false;
  }
}

function openGuestConversion() {
  if (!state.user?.is_guest || document.querySelector('#guest-conversion')) return;
  const dialog = openDialog('guest-conversion', 'Save your practice', `
    <p class="subtle">Create an account to keep your resume and interview history and continue practising.</p>
    <form id="guest-conversion-form">
      <div class="field"><label for="convert-name">Full name</label><input id="convert-name" name="full_name" autocomplete="name" maxlength="160" required autofocus></div>
      <div class="field"><label for="convert-email">Email</label><input id="convert-email" name="email" type="email" autocomplete="username" required></div>
      <div class="field"><label for="convert-password">Password</label><input id="convert-password" name="password" type="password" autocomplete="new-password" minlength="12" maxlength="128" required></div>
      <p class="form-error" role="alert"></p>
    </form>`,
  '<button class="btn btn-quiet" type="button" data-close-dialog>Maybe later</button><button class="btn btn-primary" type="submit" form="guest-conversion-form">Create account</button>');
  const form = dialog.querySelector('form');
  const submit = dialog.querySelector('[type="submit"]');
  form.addEventListener('submit', async event => {
    event.preventDefault();
    submit.disabled = true;
    const error = form.querySelector('[role="alert"]');
    error.textContent = '';
    try {
      const fields = Object.fromEntries(new FormData(form));
      const session = await authApi.convertGuest(fields);
      dialog.close();
      if (session.verification_required || session.email_verification_token) {
        beginEmailVerification(fields.email, { token: session.email_verification_token, timing: session.verification, returnView: state.view });
      } else {
        applySession(session);
        render();
        showToast('Account created', 'Your practice is saved in History.');
        loadUserData();
      }
    } catch (failure) {
      error.textContent = normalizeApiError(failure);
    } finally {
      submit.disabled = false;
    }
  });
}

async function openAnalyticsPreferences() {
  if (document.querySelector('#analytics-preferences')) return;
  const dialog = openDialog('analytics-preferences', 'Privacy and analytics', `
    <p class="subtle">Optional analytics help us understand which parts of interview practice work. If you allow them, we use a browser identifier to count visits and record activity, device type, broad role categories, durations, and service errors.</p>
    <p class="subtle">Resumes, audio, transcripts, passwords, and feedback comments stay out of analytics. The app uses a separate cookie to keep your session active.</p>
    <p id="analytics-preference-status" role="status" class="subtle">Checking your preference…</p>`,
    '<button type="button" class="btn btn-quiet" data-close-dialog>Close</button><button type="button" class="btn btn-secondary" id="analytics-toggle" disabled></button>');
  const status = dialog.querySelector('#analytics-preference-status');
  const toggle = dialog.querySelector('#analytics-toggle');
  const show = enabled => {
    status.textContent = enabled ? 'Optional analytics are on.' : 'Optional analytics are off.';
    toggle.textContent = enabled ? 'Disable analytics' : 'Allow analytics';
    toggle.disabled = false;
  };
  let enabled;
  try {
    ({ enabled } = await analyticsApi.consent());
    show(enabled);
  } catch (error) {
    status.textContent = normalizeApiError(error);
    return;
  }
  toggle.addEventListener('click', async () => {
    toggle.disabled = true;
    try {
      ({ enabled } = await analyticsApi.setConsent(!enabled));
      show(enabled);
    } catch (error) {
      status.textContent = normalizeApiError(error);
      toggle.disabled = false;
    }
  });
}

function setEmailVerificationTiming(pending, timing) {
  if (!timing) return;
  const now = Date.now();
  pending.expiresAt = now + timing.expires_in * 1000;
  pending.resendAt = now + timing.resend_in * 1000;
}

function beginEmailVerification(email, { token, timing, returnView, message = '' } = {}) {
  state.emailVerification = { email, token, returnView };
  setEmailVerificationTiming(state.emailVerification, timing);
  state.emailActionToken = null;
  state.authMode = 'verify-code';
  state.authMessage = message;
  state.view = 'auth';
  window.history.replaceState({}, '', '#email-verification');
  render();
  window.scrollTo(0, 0);
  document.querySelector('[data-email-digit]').focus();
}

function auth() {
  const mode = state.authMode;
  const pending = state.emailVerification;
  const form = {
    login: ['Welcome back', '', 'Sign in'],
    register: ['Create your account', '', 'Create account'],
    resend: ['Verify your email', 'Request a new verification code.', 'Send code'],
    forgot: ['Forgot your password?', 'Request a link to choose a new password.', 'Send reset link'],
    verify: ['Verify your email', 'Enter your account password to confirm this address.', 'Verify email'],
    'verify-code': ['Verify your email', pending?.email ? `Enter the six-digit code for ${escapeHtml(pending.email)}. Check your spam folder if it hasn’t arrived.` : 'Enter the code from your email or request a new one.', 'Verify email'],
    reset: ['Choose a new password', 'Use at least 12 characters.', 'Reset password'],
  }[mode];
  const collectingEmail = ['login', 'register', 'resend', 'forgot'].includes(mode) || (mode === 'verify-code' && !pending?.email);
  const collectingPassword = ['login', 'register', 'reset', 'verify'].includes(mode) || (mode === 'verify-code' && !pending?.token);
  const newPassword = ['register', 'reset'].includes(mode);
  shell(`<main class="auth-layout">
    <section class="auth-visual">
      ${brand(false, true)}
      <div class="auth-story">
        <h2>Practice for the role you want.</h2>
        <p>Get questions tailored to your resume and feedback on your answers.</p>
      </div>
      ${orbitArtwork('auth-art')}
    </section>
    <section class="auth-pane">
      <form class="auth-form" id="auth-form">
        <header><h1>${form[0]}</h1>${form[1] ? `<p class="subtle">${form[1]}</p>` : ''}</header>
        ${mode === 'register' ? '<div class="field"><label for="auth-name">Full name</label><input id="auth-name" name="name" autocomplete="name" maxlength="160" required></div>' : ''}
        ${collectingEmail ? '<div class="field"><label for="auth-email">Email</label><input id="auth-email" name="email" type="email" autocomplete="username" placeholder="you@example.com" required></div>' : ''}
        ${mode === 'verify-code' ? emailCodeMarkup() : ''}
        ${collectingPassword ? `<div class="field auth-password">
          <label for="auth-password">Password</label>
          <input id="auth-password" name="password" type="password" autocomplete="${newPassword ? 'new-password' : 'current-password'}" minlength="${newPassword ? 12 : 1}" maxlength="128" required>
          ${mode === 'login' ? '<button class="text-button" data-auth-mode="forgot" type="button">Forgot password?</button>' : ''}
        </div>` : ''}
        ${mode === 'login' ? '<div class="field" id="auth-mfa-field" hidden><label for="auth-code">Authenticator code</label><input id="auth-code" name="code" autocomplete="one-time-code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6"></div>' : ''}
        <p id="auth-error" class="form-error" role="alert"></p>
        ${mode === 'verify-code' && pending?.token ? '<button class="text-button" id="verification-password" type="button" hidden>Use account password</button>' : ''}
        <p id="auth-message" class="subtle" role="status">${escapeHtml(state.authMessage || '')}</p>
        <div class="auth-actions">
          <button class="btn btn-primary" id="auth-submit" type="submit">${form[2]}</button>
          ${mode === 'login' ? '<button class="btn btn-secondary" id="try-guest" type="button">Continue as guest</button>' : ''}
        </div>
        <p class="auth-switch">
          ${mode === 'login' ? '<button class="text-button" data-auth-mode="register" type="button">Create an account</button>' : `<button class="text-button" data-auth-mode="login" type="button">${mode === 'verify-code' && pending?.returnView ? (pending.returnView === 'profile' ? 'Back to settings' : 'Back to practice') : 'Back to sign in'}</button>`}
        </p>
      </form>
      <footer class="auth-footer">
        ${['login', 'register', 'verify'].includes(mode) ? '<button class="text-button" data-auth-mode="resend" type="button">Resend verification</button>' : ''}
        ${mode === 'verify-code' ? '<button class="text-button" id="resend-email-code" type="button">Resend code</button>' : ''}
        ${mode === 'reset' ? '<button class="text-button" data-auth-mode="forgot" type="button">Forgot password?</button>' : ''}
        <button class="text-button" type="button" data-analytics-preferences>Privacy &amp; analytics</button>
      </footer>
    </section>
  </main>`, true);
}

function feedbackList(title, glyph, tone, entries, empty) {
  return `<section class="card panel feedback-panel">
    <div class="panel-heading"><span class="tile-icon ${tone}">${icon(glyph)}</span><h2>${title}</h2></div>
    ${entries?.length ? `<ul>${entries.map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ul>` : `<p class="muted">${empty}</p>`}
  </section>`;
}
function productFeedbackMarkup() {
  return `<section class="card panel product-feedback" id="product-feedback" aria-labelledby="product-feedback-title" hidden>
    <div>
      <h2 id="product-feedback-title">How was your interview?</h2>
      <p class="subtle" role="status">Select a star to send your rating.</p>
      <p class="form-error" role="alert"></p>
    </div>
    <fieldset class="rating-stars" aria-label="Overall satisfaction">
      ${[1, 2, 3, 4, 5].map(value => `<button type="button" value="${value}" aria-label="${value} ${value === 1 ? 'star' : 'stars'} out of 5">${icon('star')}</button>`).join('')}
    </fieldset>
  </section>`;
}

function bindProductFeedback(section, id, submitted) {
  const stars = section.querySelector('fieldset');
  const status = section.querySelector('[role="status"]');
  const error = section.querySelector('[role="alert"]');
  const showThanks = () => {
    status.textContent = 'Thanks for sharing your feedback.';
    stars.hidden = true;
  };
  if (submitted) showThanks();
  section.hidden = false;

  stars.addEventListener('click', async event => {
    const star = event.target.closest('button');
    if (!star || stars.disabled) return;
    stars.disabled = true;
    star.classList.add('selected');
    status.textContent = 'Saving your rating…';
    error.textContent = '';
    try {
      await interviewApi.productFeedback(id, { satisfaction: Number(star.value) });
      showThanks();
    } catch (failure) {
      status.textContent = 'Select a star to try again.';
      error.textContent = normalizeApiError(failure, 'Could not save your rating.');
      star.classList.remove('selected');
      stars.disabled = false;
    }
  });
}

async function resultsFromApi() {
  const id = state.interviewId;
  shell(`<main class="page results-page">
    ${pageHeading('Interview feedback', '', '<button class="btn btn-primary" data-view="resume">Practice again ' + icon('arrow') + '</button>')}
    ${id ? productFeedbackMarkup() : ''}
    <div id="result-content"><p class="card panel muted" role="status">Loading feedback…</p></div>
    ${id && state.user?.is_guest ? '<section class="card panel"><h2>Keep your interview results</h2><p class="subtle">Save your practice to an account and continue on another device.</p><button class="btn btn-primary" type="button" data-convert-guest>Create an account</button></section>' : ''}
  </main>`);
  const content = document.querySelector('#result-content');
  window.scrollTo(0, 0);
  if (!id) {
    content.textContent = 'Choose an interview from History to view feedback.';
    return;
  }
  try {
    const deadline = performance.now() + FEEDBACK_POLL_TIMEOUT_MS;
    const read = () => retryTransientInterviewRequest(() => requestWithTimeout(signal => interviewApi.get(id, signal)));
    let interview = await read();
    if (!content.isConnected) return;
    if (interview.status === 'COMPLETED') {
      bindProductFeedback(content.parentElement.querySelector('#product-feedback'), id, interview.product_feedback_submitted);
    }
    while (content.isConnected && interview.status === 'COMPLETED' && !interview.final_feedback_json && performance.now() < deadline) {
      content.querySelector('[role="status"]').textContent = 'Preparing your interview feedback…';
      await new Promise(resolve => setTimeout(resolve, 1800));
      if (!content.isConnected) return;
      interview = await read();
    }
    if (!content.isConnected) return;
    const feedback = interview.final_feedback_json;
    if (!feedback) {
      showFeedbackRetry(content, 'Your feedback is still being prepared.');
      return;
    }
    const evaluations = await retryTransientInterviewRequest(
      () => requestWithTimeout(signal => interviewApi.feedback(id, signal)),
    ).catch(() => null);
    if (!content.isConnected) return;
    const score = interview.overall_score == null ? null : Math.max(0, Math.min(100, Math.round(interview.overall_score)));
    const historyItem = state.interviews.find(item => item.id === id);
    if (historyItem) Object.assign(historyItem, { status: interview.status, score: interview.overall_score });
    const dimensions = [
      ['Technical accuracy', 'technical_score'], ['Communication', 'communication_score'],
      ['Relevance', 'relevance_score'], ['Depth', 'clarity_score'],
      ['Problem solving', 'confidence_score'],
    ];
    content.innerHTML = `
      <section class="results-hero">
        <div class="result-intro"><p class="result-format">${escapeHtml(interview.interview_type)} · ${escapeHtml(interview.difficulty)}</p>
          <h2>Interview complete</h2>
        </div>
        ${score == null ? '' : `<figure class="score-figure"><div class="score-ring" style="--result-score:${score}%"><strong>${score}</strong><span>/ 100</span></div><figcaption>Overall score</figcaption></figure>`}
        <p class="result-summary">${escapeHtml(feedback.summary)}</p>
      </section>
      <div class="result-grid">
        ${feedbackList('What worked', 'check', 'mint', feedback.strengths, 'No strengths were recorded.')}
        ${feedbackList('Where to improve', 'chart', 'lavender', feedback.weaknesses, 'No improvement areas were recorded.')}
        ${feedbackList('Practice next', 'target', 'lavender', feedback.recommended_practice, 'No practice topics were recorded.')}
        ${evaluations?.length ? `<section class="card panel score-breakdown"><h2>Average answer scores</h2>
          ${dimensions.map(([label, key]) => {
            const value = Math.max(0, Math.min(100, Math.round(evaluations.reduce((sum, item) => sum + (Number(item[key]) || 0), 0) / evaluations.length)));
            return `<div class="score-line"><span>${label}</span><strong>${value}%</strong><meter min="0" max="100" value="${value}" aria-label="${label}"></meter></div>`;
          }).join('')}</section>` : ''}
      </div>`;
    if (!evaluations) {
      const status = document.createElement('div');
      content.append(status);
      showFeedbackRetry(status, 'Could not load the answer scores.');
    }
  } catch (error) {
    if (content.isConnected) showFeedbackRetry(content, normalizeApiError(error, 'Could not load interview feedback.'));
  }
}

function showFeedbackRetry(content, message) {
  content.innerHTML = `<div class="card panel"><p role="status">${escapeHtml(message)}</p><button class="btn btn-secondary" type="button">Check feedback again</button></div>`;
  content.querySelector('button').addEventListener('click', resultsFromApi);
}
function updateRealtimeStatus(statusText) {
  const status = document.querySelector('#voice-status');
  const presence = document.querySelector('#ai-presence');
  const stageStatus = document.querySelector('#stage-status');
  if (status) status.textContent = statusText;
  if (stageStatus) stageStatus.textContent = statusText;
  if (presence) presence.dataset.state = state.interviewState;
  updateRealtimeMediaUi();
}

function setRealtimeState(nextState, statusText) {
  state.interviewState = nextState;
  updateRealtimeStatus(statusText || nextState.replaceAll('_', ' '));
}

function updateRealtimeTranscript() {
  const transcript = document.querySelector('#live-transcript-text');
  if (!transcript) return;
  let hint = 'Speak when you’re ready. Pause briefly to finish.';
  if (state.interviewState === 'PROCESSING_ANSWER') hint = 'Processing your answer…';
  else if (state.retryVoiceAnswer && state.pendingRecording) hint = 'Select Retry answer to send your recording again, or type your answer.';
  const text = voiceAnswerDraft() || hint;
  if (transcript.textContent !== text) transcript.textContent = text;
  const editButton = document.querySelector('#type-answer');
  if (editButton) editButton.textContent = voiceAnswerDraft() ? 'Edit transcript' : 'Type answer';
  updateSpokenSubmit();
}

function updateSpokenSubmit() {
  const submit = document.querySelector('#submit-spoken-answer');
  if (!submit) return;
  submit.hidden = usesTextAnswer() || state.retryVoiceAnswer || !(
    state.recordedSpeech?.hasRecording
  );
  submit.disabled = state.processingAnswer || !['LISTENING', 'USER_SPEAKING'].includes(state.interviewState);
}

function clearSilenceTimer() { if (state.silenceTimer) { clearTimeout(state.silenceTimer); state.silenceTimer = null; } }

function stopListening() {
  clearSilenceTimer();
  state.listeningAcknowledgments?.pause();
  state.speechRecognition?.stop();
  state.recordedSpeech?.stop();
}

function pauseListening() {
  clearSilenceTimer();
  state.listeningAcknowledgments?.pause();
  state.speechRecognition?.stop();
  state.recordedSpeech?.pause();
}

function noteListeningSpeech() {
  if (state.speaker) state.listeningAcknowledgments?.noteSpeech();
}

function normalizeSpeechText(value) { return value.toLowerCase().replace(/[^\p{L}\p{M}\p{N}\s]/gu, ' ').replace(/\s+/g, ' ').trim(); }
function speechSimilarity(left, right) {
  const leftWords = new Set(normalizeSpeechText(left).split(' ').filter(Boolean));
  const rightWords = new Set(normalizeSpeechText(right).split(' ').filter(Boolean));
  if (!leftWords.size || !rightWords.size) return 0;
  const overlap = [...leftWords].filter(word => rightWords.has(word)).length;
  return (2 * overlap) / (leftWords.size + rightWords.size);
}
function isQuestionEcho(transcript) {
  const question = state.remoteQuestion || '';
  const words = normalizeSpeechText(transcript).split(' ');
  return words.length <= normalizeSpeechText(question).split(' ').length + 2 && speechSimilarity(transcript, question) > 0.8;
}
function voiceAnswerDraft() { return state.transcript || state.recordingPreview || ''; }
function answerDurationSeconds() {
  return state.answerStartedAt ? Math.min(3600, Math.round((performance.now() - state.answerStartedAt) / 1000)) : null;
}

function usesTextAnswer() {
  return state.answerMode === 'code' || state.sttFallback;
}

function setActiveQuestion(question) {
  state.listeningAcknowledgments?.reset();
  Object.assign(state, {
    currentQuestionId: question.id,
    remoteQuestion: question.question_text.replace(/^Hi [^,\r\n]+, welcome\. /, ''),
    question: question.question_number,
    answerMode: question.answer_mode || 'speech',
    answerDraft: '',
    transcript: '',
    recordingPreview: '',
    pendingRecording: null,
    retryVoiceAnswer: false,
    answerStartedAt: 0,
    welcomePending: false,
  });
}

function showInterviewResults() {
  document.querySelector('#end-dialog')?.close();
  document.querySelector('#leave-warning-modal')?.close();
  cleanupRealtimeInterview();
  window.onbeforeunload = null;
  state.interviewState = 'INTERVIEW_COMPLETE';
  state.view = 'results';
  render();
  loadUserData();
}

function beginListening() {
  if (state.view !== 'interview' || state.processingAnswer || state.interviewState === 'INTERVIEW_COMPLETE') return;
  state.answerStartedAt ||= performance.now();
  if (state.answerMode === 'code') {
    stopListening();
    setRealtimeState('LISTENING', 'Ready for your code');
    return;
  }
  if (state.microphoneStatus === 'MIC_STARTING' && !state.sttFallback) {
    setRealtimeState('LISTENING', 'Waiting for microphone access…');
    return;
  }
  if (state.sttFallback || !state.microphoneStream?.getAudioTracks().some(track => track.readyState === 'live')) {
    state.sttFallback = true;
    stopListening();
    setRealtimeState('LISTENING', 'Ready for a typed answer');
    return;
  }
  if (state.micPaused) {
    setRealtimeState('LISTENING', 'Microphone paused');
    return;
  }
  if (state.retryVoiceAnswer) {
    setRealtimeState('LISTENING', 'Your answer is ready to retry.');
    return;
  }
  beginRecordedAnswer();
}

function updateRecordingPreview(text) {
  if (!['LISTENING', 'USER_SPEAKING'].includes(state.interviewState) || state.processingAnswer) return;
  const preview = text.trim();
  if (!preview || containsQuestionPlayback(preview)) return;
  state.recordingPreview = preview;
  updateRealtimeTranscript();
}

function startBrowserPreview() {
  if (state.recordingPreview || state.micPaused || !state.recordedSpeech?.hasRecording) return;
  state.speechRecognition.start({ onTranscript: updateRecordingPreview });
}

function beginRecordedAnswer() {
  if (state.view !== 'interview' || usesTextAnswer() || state.processingAnswer || state.micPaused) return;
  clearSilenceTimer();
  state.listeningAcknowledgments?.pause();
  if (state.pendingRecording) {
    setRealtimeState('LISTENING', 'Your recording is ready to retry.');
    return;
  }
  const recordingFailed = () => {
    activateTextInput();
    showToast('Microphone recording unavailable', 'Try the microphone again or type your answer.');
  };
  if (!state.recordedSpeech?.available) {
    recordingFailed();
    return;
  }
  setRealtimeState('LISTENING', 'Recording… Pause briefly to finish or select Submit answer.');
  try {
    if (state.recordedSpeech.hasRecording) {
      state.recordedSpeech.resume();
    } else {
      state.recordingPreview = '';
      state.useBrowserPreview = !state.useLivePreview;
      state.recordedSpeech.start(state.microphoneStream, {
        silenceMs: state.answerSilenceMs,
        recordingLimitSeconds: state.answerRecordingLimitSeconds,
        livePreview: state.useLivePreview,
        onSpeech: () => {
          clearSilenceTimer();
          setRealtimeState('USER_SPEAKING', 'Listening to your answer…');
        },
        onSpeechActivity: noteListeningSpeech,
        onTranscript: updateRecordingPreview,
        onPreviewUnavailable: () => {
          state.useBrowserPreview = true;
          startBrowserPreview();
        },
        onSilence: () => submitRecordedAnswer(),
        onIdleLimit: () => {
          state.recordedSpeech.stop();
          beginRecordedAnswer();
        },
        onLimit: () => {
          showToast('Recording limit reached', 'Review your answer after transcription.');
          submitRecordedAnswer({ review: true });
        },
        onInterrupted: () => submitRecordedAnswer({ review: true }),
        onError: recordingFailed,
      });
    }
    if (state.useBrowserPreview) startBrowserPreview();
    updateRealtimeTranscript();
    if (!state.recordedSpeech.heardSpeech) {
      state.silenceTimer = setTimeout(() => updateRealtimeStatus('Take your time. I’m listening.'), VOICE_SILENCE_TIMEOUT_MS);
    }
  } catch {
    recordingFailed();
  }
}

async function requestWithTimeout(send, timeoutMs = INTERVIEW_REQUEST_TIMEOUT_MS, signal) {
  const request = new AbortController();
  const abort = () => request.abort(signal.reason);
  if (signal?.aborted) abort();
  signal?.addEventListener('abort', abort, { once: true });
  const timeout = setTimeout(() => request.abort(new DOMException('The request timed out. Please try again.', 'TimeoutError')), timeoutMs);
  try {
    return await send(request.signal);
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener('abort', abort);
  }
}

async function retryTransientInterviewRequest(send, signal) {
  try {
    return await send();
  } catch (error) {
    const retryable = error instanceof TypeError || error.name === 'TimeoutError' || error.status >= 500
      || (error.status === 429 && !error.retryAfter);
    if (signal?.aborted || !retryable) throw error;
    await new Promise(resolve => setTimeout(resolve, 450));
    if (signal?.aborted) throw error;
    return send();
  }
}

function containsQuestionPlayback(text) {
  const normalized = normalizeSpeechText(text);
  return isQuestionEcho(text) || [state.remoteQuestion, state.welcomeText].some(playback => {
    if (!playback) return false;
    const phrase = normalizeSpeechText(playback);
    return phrase.split(' ').length >= 4 && ` ${normalized} `.includes(` ${phrase} `);
  });
}

async function submitRecordedAnswer({ review = false } = {}) {
  if (state.view !== 'interview' || state.processingAnswer || usesTextAnswer()
      || (!state.pendingRecording && !state.recordedSpeech?.hasRecording)) return;
  const controller = new AbortController();
  state.transcriptionRequest = controller;
  clearSilenceTimer();
  state.speechRecognition?.stop();
  state.processingAnswer = true;
  state.retryVoiceAnswer = false;
  setRealtimeState('PROCESSING_ANSWER', 'Finishing your recording…');
  updateRealtimeTranscript();
  try {
    const retrying = Boolean(state.pendingRecording);
    const capture = state.pendingRecording || await state.recordedSpeech.finish();
    if (state.transcriptionRequest !== controller) return;
    if (!capture?.recording?.size) throw new Error('No complete recording is available.');
    state.pendingRecording = { ...capture, review: review || capture.review || capture.interrupted };
    if (!retrying && !state.pendingRecording.review && state.speaker) state.listeningAcknowledgments?.acknowledge();
    updateRealtimeStatus('Transcribing your answer with Whisper…');
    const result = await requestWithTimeout(signal => voiceApi.transcribe(capture.recording, {
      signal, language: state.language, interviewId: state.interviewId,
    }), capture.durationMs >= 29000 ? LONG_TRANSCRIPTION_TIMEOUT_MS : TRANSCRIPTION_TIMEOUT_MS, controller.signal);
    if (state.transcriptionRequest !== controller) return;
    const transcript = result.text?.trim();
    if (!transcript || !/[\p{L}\p{N}]/u.test(transcript)) {
      const error = new Error('Whisper did not recognize any speech.');
      error.status = 422;
      throw error;
    }
    state.transcript = transcript;
    state.processingAnswer = false;
    state.transcriptionRequest = null;
    if (result.needs_review || state.pendingRecording.review || containsQuestionPlayback(transcript)) {
      state.retryVoiceAnswer = true;
      setRealtimeState('LISTENING', 'Review your transcript before submitting.');
      updateRealtimeTranscript();
      return;
    }
    state.pendingRecording = null;
    state.recordingPreview = '';
    await submitInterviewTurn(transcript);
  } catch (error) {
    if (state.transcriptionRequest !== controller) return;
    state.processingAnswer = false;
    if ([413, 415, 422].includes(error.status)) state.pendingRecording = null;
    if (state.pendingRecording) {
      state.retryVoiceAnswer = true;
      setRealtimeState('LISTENING', 'Your recording is ready to retry.');
    } else if (voiceAnswerDraft()) {
      activateTextInput(true);
    } else {
      beginListening();
    }
    updateRealtimeTranscript();
    showToast('Could not transcribe your answer', normalizeApiError(error));
  } finally {
    if (state.transcriptionRequest === controller) state.transcriptionRequest = null;
    state.listeningAcknowledgments?.pause();
  }
}

function speakCurrentQuestion() {
  if (!state.remoteQuestion || state.view !== 'interview' || state.processingAnswer) return;
  pauseListening();
  if (!state.speaker || !state.textToSpeech?.available) {
    beginListening();
    return;
  }
  setRealtimeState('AI_THINKING', 'Preparing question audio…');
  const welcome = state.welcomePending ? state.welcomeText : '';
  const spokenQuestion = [welcome, state.remoteQuestion].filter(Boolean).join(' ');
  state.textToSpeech.speak(spokenQuestion, {
    questionId: state.currentQuestionId,
    onStart: () => setRealtimeState('AI_SPEAKING', 'AI is speaking...'),
    onEnd: () => {
      state.welcomePending = false;
      beginListening();
    },
    onError: error => {
      showToast('Question audio could not play', error.name === 'NotAllowedError'
        ? 'Select Repeat question to enable playback.'
        : 'You can read the question or select Repeat question to retry.');
      beginListening();
    },
  });
}

async function submitTypedAnswer() {
  const manualInput = document.querySelector('#manual-answer-input');
  const answerText = (manualInput?.value || '').trim();
  if (state.processingAnswer || !state.currentQuestionId || !answerText) return;
  if (state.answerMode !== 'code' && (!/[\p{L}\p{N}]/u.test(answerText) || isQuestionEcho(answerText))) {
    showToast('Please try your answer again', 'Enter your own answer before submitting.');
    return;
  }
  state.answerDraft = answerText;
  await submitInterviewTurn(answerText);
}

async function submitInterviewTurn(answerText = '', skipped = false) {
  if (state.processingAnswer || !state.currentQuestionId || state.view !== 'interview') return;
  const { interviewId: id, currentQuestionId: questionId } = state;
  const signal = state.interviewSession.signal;
  const current = () => !signal.aborted && state.currentQuestionId === questionId && state.view === 'interview';
  const payload = { question_id: questionId, answer_text: answerText, skipped, response_duration_seconds: answerDurationSeconds() };
  state.processingAnswer = true;
  pauseListening();
  state.textToSpeech?.stop();
  if (!skipped && !usesTextAnswer()) state.transcript = answerText;
  setRealtimeState('PROCESSING_ANSWER', 'Preparing the next question…');
  updateRealtimeTranscript();
  try {
    const send = () => requestWithTimeout(request => interviewApi.answer(id, payload, request), INTERVIEW_REQUEST_TIMEOUT_MS, signal);
    const response = await retryTransientInterviewRequest(send, signal);
    if (!current()) return;
    const next = response.is_complete ? null : response.next_question
      || await requestWithTimeout(request => interviewApi.currentQuestion(id, request), INTERVIEW_REQUEST_TIMEOUT_MS, signal);
    if (current()) {
      if (next) advanceInterview(next);
      else closeInterviewTurn(response.closing_text);
    }
  } catch (error) {
    if (!current()) return;
    if (error.detail === 'Interview duration has expired') {
      state.processingAnswer = false;
      await finishInterview(true);
      return;
    }
    if (error.status === 409) {
      try {
        const next = await requestWithTimeout(request => interviewApi.currentQuestion(id, request), INTERVIEW_REQUEST_TIMEOUT_MS, signal);
        if (!current()) return;
        if (!next) return closeInterviewTurn();
        if (next.id !== questionId) return advanceInterview(next);
      } catch {
        if (!current()) return;
      }
    }
    state.processingAnswer = false;
    if (skipped) {
      beginListening();
    } else {
      state.retryVoiceAnswer = !usesTextAnswer();
      setRealtimeState('LISTENING', 'Your answer is ready to retry.');
      updateRealtimeTranscript();
    }
    showToast(skipped ? 'Could not skip question' : 'Could not confirm your answer', normalizeApiError(error));
  }
}

function advanceInterview(next) {
  stopListening();
  const main = document.querySelector('.live-main');
  const hadFocus = main.contains(document.activeElement);
  setActiveQuestion(next);
  state.processingAnswer = false;
  main.innerHTML = interviewQuestionMarkup();
  bindInterviewAnswerEvents();
  if (hadFocus) {
    const focus = main.querySelector(usesTextAnswer() ? '#manual-answer-input' : 'h1');
    focus.tabIndex = usesTextAnswer() ? 0 : -1;
    updateRealtimeMediaUi();
    focus.focus({ preventScroll: true });
  }
  speakCurrentQuestion();
}

function closeInterviewTurn(closingText) {
  setRealtimeState('INTERVIEW_COMPLETE', 'Interview complete');
  if (closingText && state.speaker && state.textToSpeech?.available) {
    state.textToSpeech.speak(closingText, { interviewId: state.interviewId, onEnd: showInterviewResults, onError: showInterviewResults });
  } else showInterviewResults();
}

async function initializeRealtimeInterview() {
  const signal = state.interviewSession.signal;
  const initialQuestionId = state.currentQuestionId;
  state.speechRecognition = new BrowserSpeechToTextProvider(state.language);
  state.recordedSpeech = new RecordedSpeechProvider(state.language);
  state.useLivePreview = false;
  state.useBrowserPreview = true;
  state.recordedTranscriptionAvailable = true;
  state.answerSilenceMs = DEFAULT_ANSWER_SILENCE_MS;
  state.answerRecordingLimitSeconds = state.user?.is_guest ? 120 : 300;
  state.textToSpeech = new BrowserTextToSpeechProvider(state.language);
  if (state.interviewerVoice) state.textToSpeech.preferServer = true;
  state.listeningAcknowledgments = new ListeningAcknowledgments(state.interviewId, state.language);
  toggleCamera();
  requestPracticeMicrophone().then(() => {
    if (!signal.aborted && state.interviewState === 'LISTENING' && !state.processingAnswer) beginListening();
  });
  const settings = await requestWithTimeout(request => voiceApi.settings({
    period: state.welcomePeriod, interviewerVoice: state.interviewerVoice, language: state.language, signal: request,
  }), 1500, signal).catch(() => null);
  if (signal.aborted) return;
  if (settings?.use_server_synthesis) state.textToSpeech.preferServer = true;
  state.useLivePreview = Boolean(settings?.use_live_transcription);
  state.useBrowserPreview = !state.useLivePreview;
  state.answerSilenceMs = settings?.answer_silence_ms || DEFAULT_ANSWER_SILENCE_MS;
  state.answerRecordingLimitSeconds = settings?.answer_recording_limit_seconds || state.answerRecordingLimitSeconds;
  state.recordedTranscriptionAvailable = settings?.recorded_transcription_available !== false;
  if (!state.recordedTranscriptionAvailable) activateTextInput();
  if (settings?.welcome_text) {
    state.welcomeText = settings.welcome_text;
    const welcome = document.querySelector('#interview-welcome');
    if (welcome) welcome.textContent = state.welcomeText;
  }
  if (state.currentQuestionId === initialQuestionId && !state.processingAnswer) speakCurrentQuestion();
}

async function requestPracticeMicrophone() {
  if (state.microphoneStream?.getAudioTracks().some(track => track.readyState === 'live')) return true;
  stopInterviewMedia(state.microphoneStream);
  state.microphoneStream = null;
  if (!window.isSecureContext && !['localhost', '127.0.0.1'].includes(window.location.hostname)) {
    state.sttFallback = true;
    state.microphoneStatus = 'MIC_ERROR';
    updateRealtimeMediaUi();
    showToast('Microphone requires HTTPS', 'Open InterviewAI over HTTPS to allow microphone access.');
    return false;
  }
  const signal = state.interviewSession.signal;
  state.microphoneStatus = 'MIC_STARTING';
  updateRealtimeMediaUi();
  try {
    const stream = await requestInterviewMicrophone();
    if (signal.aborted || state.microphoneStatus !== 'MIC_STARTING') {
      stopInterviewMedia(stream);
      return false;
    }
    state.microphoneStream = stream;
    state.microphoneStatus = 'MIC_ON';
    state.sttFallback = false;
    for (const track of stream.getAudioTracks()) {
      track.addEventListener('ended', () => {
        if (signal.aborted || state.microphoneStream !== stream || usesTextAnswer()) return;
        if (state.recordedSpeech?.hasRecording) {
          submitRecordedAnswer({ review: true });
        } else {
          activateTextInput();
        }
      }, { once: true });
    }
    updateRealtimeMediaUi();
    return true;
  } catch (error) {
    const message = error?.name === 'NotAllowedError'
      ? 'Microphone permission was denied. Allow microphone access in browser settings.'
      : error?.name === 'NotFoundError'
        ? 'No microphone device was found.'
        : 'Microphone access could not be started.';
    if (!signal.aborted && state.microphoneStatus === 'MIC_STARTING') {
      state.microphoneStatus = 'MIC_ERROR';
      state.sttFallback = true;
      updateRealtimeMediaUi();
      showToast('Microphone unavailable', message);
    }
    return false;
  }
}

function canSwitchToText() {
  return !state.processingAnswer || Boolean(state.transcriptionRequest);
}

function activateTextInput(focus = false) {
  if (state.view !== 'interview' || !canSwitchToText()) return;
  if (state.processingAnswer) {
    state.transcriptionRequest.abort();
    state.transcriptionRequest = null;
    state.processingAnswer = false;
  }
  state.answerDraft ||= voiceAnswerDraft();
  state.sttFallback = true;
  stopListening();
  state.pendingRecording = null;
  state.recordingPreview = '';
  state.retryVoiceAnswer = false;
  stopInterviewMedia(state.microphoneStream);
  state.microphoneStream = null;
  state.microphoneStatus = 'MIC_OFF';
  const speaking = ['AI_THINKING', 'AI_SPEAKING'].includes(state.interviewState);
  if (!speaking) setRealtimeState('LISTENING', 'Ready for a typed answer');
  updateRealtimeMediaUi();
  if (focus) document.querySelector('#manual-answer-input')?.focus();
}

async function toggleMicrophone() {
  if (state.processingAnswer || !state.recordedTranscriptionAvailable || state.answerMode === 'code' || state.microphoneStatus === 'MIC_STARTING') return;
  if (!state.sttFallback && state.microphoneStream && !state.micPaused) {
    state.micPaused = true;
    pauseListening();
    if (['AI_THINKING', 'AI_SPEAKING'].includes(state.interviewState)) updateRealtimeMediaUi();
    else setRealtimeState('LISTENING', 'Microphone paused');
    return;
  }
  const signal = state.interviewSession.signal;
  const available = await requestPracticeMicrophone();
  if (signal.aborted) return;
  if (available) {
    state.micPaused = false;
    updateRealtimeMediaUi();
    if (!['AI_THINKING', 'AI_SPEAKING'].includes(state.interviewState)) beginListening();
  } else {
    if (!['AI_THINKING', 'AI_SPEAKING'].includes(state.interviewState)) setRealtimeState('LISTENING', 'Ready for a typed answer');
    document.querySelector('#manual-answer-input')?.focus();
  }
}

function cleanupRealtimeInterview() {
  state.interviewSession?.abort();
  state.interviewSession = null;
  stopListening();
  state.listeningAcknowledgments?.dispose();
  state.listeningAcknowledgments = null;
  state.transcriptionRequest?.abort();
  state.transcriptionRequest = null;
  state.pendingRecording = null;
  state.recordingPreview = '';
  state.textToSpeech?.stop();
  stopInterviewMedia(state.mediaStream);
  stopInterviewMedia(state.microphoneStream);
  state.mediaStream = null;
  state.microphoneStream = null;
  state.cameraStatus = 'CAMERA_OFF';
  state.microphoneStatus = 'MIC_OFF';
  state.speechRecognition = null;
  state.recordedSpeech = null;
  state.textToSpeech = null;
  state.processingAnswer = false;
  state.interviewDeadline = null;
  state.timerEnded = false;
  clearInterval(timerId);
}

async function toggleCamera() {
  if (state.cameraStatus === 'CAMERA_STARTING') return;
  if (state.cameraStatus === 'CAMERA_ON') {
    stopInterviewMedia(state.mediaStream);
    state.mediaStream = null;
    state.cameraStatus = 'CAMERA_OFF';
    updateRealtimeMediaUi();
    return;
  }
  const signal = state.interviewSession.signal;
  state.cameraStatus = 'CAMERA_STARTING';
  updateRealtimeMediaUi();
  try {
    const stream = await requestInterviewCamera();
    if (signal.aborted) { stopInterviewMedia(stream); return; }
    state.mediaStream = stream;
    const video = document.querySelector('#user-video');
    if (!video) throw new Error('Camera preview is unavailable.');
    video.srcObject = state.mediaStream;
    video.muted = true;
    await video.play();
    if (signal.aborted) return;
    const track = stream.getVideoTracks()[0];
    state.cameraStatus = track?.readyState === 'live' && track.enabled && video.readyState >= 2 && video.videoWidth > 0 ? 'CAMERA_ON' : 'CAMERA_ERROR';
  } catch (error) {
    if (signal.aborted) return;
    stopInterviewMedia(state.mediaStream);
    state.mediaStream = null;
    state.cameraStatus = error.name === 'NotAllowedError' ? 'CAMERA_PERMISSION_DENIED' : 'CAMERA_ERROR';
    showToast('Camera unavailable');
  }
  updateRealtimeMediaUi();
}

function updateRealtimeMediaUi() {
  const cameraOn = state.cameraStatus === 'CAMERA_ON';
  const camera = document.querySelector('#camera-status');
  if (camera) camera.textContent = cameraOn ? 'Camera on' : state.cameraStatus === 'CAMERA_STARTING' ? 'Connecting…' : 'Camera off';
  const video = document.querySelector('#user-video');
  if (video) {
    if (video.srcObject !== state.mediaStream) video.srcObject = state.mediaStream;
    video.hidden = !cameraOn;
  }
  const typing = usesTextAnswer();
  const micActive = Boolean(state.microphoneStream) && !typing && !state.micPaused;
  const playingQuestion = ['AI_THINKING', 'AI_SPEAKING'].includes(state.interviewState);
  state.microphoneStream?.getAudioTracks().forEach(track => { track.enabled = micActive && !playingQuestion; });
  const controls = [
    ['#camera-toggle', cameraOn, state.cameraStatus === 'CAMERA_STARTING'],
    ['#retry-mic', micActive, !state.recordedTranscriptionAvailable || state.answerMode === 'code' || state.processingAnswer || state.microphoneStatus === 'MIC_STARTING'],
    ['#speaker-toggle', state.speaker && Boolean(state.textToSpeech?.available), !state.textToSpeech?.available],
  ];
  for (const [selector, active, disabled] of controls) {
    const button = document.querySelector(selector);
    if (!button) continue;
    button.setAttribute('aria-pressed', String(active));
    button.disabled = disabled;
  }
  const manual = document.querySelector('#manual-answer');
  const draft = document.querySelector('#manual-answer-input');
  if (manual) manual.hidden = !typing;
  const typedSubmit = document.querySelector('#manual-answer-submit');
  if (typedSubmit) typedSubmit.hidden = !typing;
  const voiceRetry = document.querySelector('#retry-voice-answer');
  if (voiceRetry) voiceRetry.hidden = typing || !state.retryVoiceAnswer;
  const typeAnswer = document.querySelector('#type-answer');
  if (typeAnswer) {
    typeAnswer.hidden = typing;
    typeAnswer.disabled = !canSwitchToText();
  }
  if (draft && draft !== document.activeElement) draft.value = state.answerDraft || '';
  const transcript = document.querySelector('#live-transcript-text');
  if (transcript) transcript.hidden = typing;
  const liveStatus = document.querySelector('.live-status');
  if (liveStatus) liveStatus.dataset.state = state.interviewState;
  ['#skip-question', '#manual-answer-submit', '#retry-voice-answer', '#end-interview'].forEach(selector => {
    const button = document.querySelector(selector);
    if (button) button.disabled = state.processingAnswer;
  });
  const replay = document.querySelector('#repeat-question');
  if (replay) replay.disabled = state.processingAnswer || !state.speaker || !state.textToSpeech?.available;
  updateSpokenSubmit();
}

function realtimeStateLabel() {
  return { IDLE: 'Preparing interview', AI_THINKING: 'Preparing question audio', AI_SPEAKING: 'Interviewer speaking', LISTENING: 'Waiting for your answer', USER_SPEAKING: 'Listening to you', PROCESSING_ANSWER: 'Saving your answer', INTERVIEW_COMPLETE: 'Interview complete', ERROR: 'Interview needs attention' }[state.interviewState] || 'Preparing interview';
}

function interviewQuestionMarkup() {
  const status = realtimeStateLabel();
  return `<article class="card interviewer-card">
      <div class="question-meta"><span class="tile-icon">${icon('spark')}</span><span>${escapeHtml(state.interviewerName)}</span><span class="question-count">Question ${state.question}</span></div>
      ${state.currentQuestionId === state.welcomeQuestionId ? `<p class="interview-welcome" id="interview-welcome">${escapeHtml(state.welcomeText)}</p>` : ''}
      <h1>${escapeHtml(state.remoteQuestion || 'Preparing your first question…')}</h1>
      <div class="live-question-actions">
        <span class="question-topic">${escapeHtml(state.type)} · ${escapeHtml(state.difficulty)}${state.answerMode === 'code' ? ' · Coding exercise' : ''}</span>
        <button class="btn btn-quiet" id="repeat-question" type="button">${icon('speaker')} Repeat question</button>
      </div>
    </article>
    <article class="card transcript-card">
      <div class="answer-heading"><h2>Your answer</h2><span class="live-status" role="status" id="stage-status">${status}</span></div>
      <p class="live-transcript" id="live-transcript-text">${escapeHtml(voiceAnswerDraft() || 'Speak when you’re ready. Your answer submits automatically after a short pause.')}</p>
      <form class="manual-answer" id="manual-answer" hidden>
        <label for="manual-answer-input">${state.answerMode === 'code' ? 'Write your code' : 'Type your response'}</label>
        <textarea id="manual-answer-input" rows="4" maxlength="30000" data-code="${state.answerMode === 'code'}" ${state.answerMode === 'code' ? 'spellcheck="false" autocapitalize="off" autocomplete="off" autocorrect="off"' : ''} placeholder="${state.answerMode === 'code' ? 'Enter your solution here…' : 'Start typing your answer…'}" required>${escapeHtml(state.answerDraft || '')}</textarea>
      </form>
      <div class="response-actions">
        <button class="btn btn-quiet" id="type-answer" type="button" hidden>Type answer</button>
        <button class="btn btn-quiet" id="skip-question" type="button">Skip question</button>
        <button class="btn btn-secondary" id="retry-voice-answer" type="button" hidden>Retry answer</button>
        <button class="btn btn-primary" id="submit-spoken-answer" type="button" hidden>Submit answer</button>
        <button class="btn btn-primary" id="manual-answer-submit" type="submit" form="manual-answer" hidden>Submit answer</button>
      </div>
    </article>`;
}

function realtimeLiveInterview() {
  window.onbeforeunload = () => 'Your interview is in progress.';
  const status = realtimeStateLabel();
  state.interviewDeadline ||= Date.now() + Number.parseInt(state.duration, 10) * 60000;
  state.timer = Math.max(0, Math.ceil((state.interviewDeadline - Date.now()) / 1000));
  shell(`<main class="live-interview" aria-label="Live interview">
    <header class="live-topbar">${brand(true)}
      <div class="live-session"><span>Interview room</span><span class="live-clock" aria-label="Time remaining">${icon('clock')} <span id="timer">${formatTime(state.timer)}</span></span></div>
    </header>
    <div class="live-workspace">
      <div class="live-main">${interviewQuestionMarkup()}</div>
      <aside class="live-stage" aria-label="Participants">
        <div class="participant ai-participant" id="ai-presence" data-state="${state.interviewState}">
          <span class="participant-label">${escapeHtml(state.interviewerName)}</span><div class="interviewer-portrait" aria-hidden="true">${waveMarkup()}</div>
          <span class="participant-state" id="voice-status">${status}</span>
        </div>
        <div class="participant user-participant">
          <span class="participant-label">You</span><span class="candidate-placeholder" aria-hidden="true">${escapeHtml(userInitials())}</span>
          <video id="user-video" autoplay playsinline muted hidden></video><span class="participant-state" id="camera-status">Camera off</span>
        </div>
      </aside>
    </div>
    <div class="live-controls">
      <div class="control-group" aria-label="Media controls">
        <button class="live-control" id="camera-toggle" aria-pressed="false" type="button">${icon('video')} <span>Camera</span></button>
        <button class="live-control" id="retry-mic" aria-pressed="false" type="button">${icon('mic')} <span>Microphone</span></button>
        <button class="live-control" id="speaker-toggle" aria-pressed="true" type="button">${icon('speaker')} <span>Speaker</span></button>
      </div>
      <button class="btn btn-danger" id="end-interview" type="button">End interview</button>
    </div>
  </main>`, true);
  updateRealtimeMediaUi();
  startTimer();
}

function emptyState(title, detail, action = '') {
  return `<div class="empty-state"><span class="tile-icon">${icon('history')}</span><h3>${title}</h3><p class="subtle">${detail}</p>${action}</div>`;
}
function sessionDate(value) {
  return value ? new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '—';
}
function sessionPhase(item) {
  if (item.status) return item.status;
  if (item.ended_at) return 'COMPLETED';
  return item.started_at ? 'IN_PROGRESS' : 'CREATED';
}
function sessionStatus(value) {
  return { COMPLETED: 'Completed', IN_PROGRESS: 'In progress', CREATED: 'Draft', ABANDONED: 'Abandoned', CANCELLED: 'Cancelled' }[value] || 'Session';
}
function startPractice() {
  return `<button class="btn btn-primary" data-view="resume" type="button">Start new interview ${icon('arrow')}</button>`;
}
function interviewRows(items, showDuration = false) {
  return `<ul class="activity-list">${items.map(item => {
    const score = item.score ?? item.overall_score;
    const duration = item.duration_seconds ?? item.actual_duration_seconds;
    const phase = sessionPhase(item);
    const status = sessionStatus(phase);
    return `<li class="activity">
      <span class="tile-icon">${icon('mic')}</span>
      <div class="activity-copy"><strong>${escapeHtml(item.interview_type || 'Interview')}</strong><small>${sessionDate(item.created_at)}${showDuration && duration != null ? ` · ${Math.max(1, Math.round(duration / 60))} min` : ''}</small></div>
      <span class="session-status ${phase === 'COMPLETED' ? 'complete' : ''}">${status}</span>
      <span class="session-score">${score == null ? '—' : `${Math.round(score)}%`}</span>
      ${phase === 'COMPLETED' ? `<button class="btn btn-quiet view-result" type="button" data-feedback-id="${escapeHtml(item.id)}" aria-label="View feedback">View feedback ${icon('arrow')}</button>` : ''}
      ${phase === 'IN_PROGRESS' ? `<button class="btn btn-quiet view-result" type="button" data-resume-interview="${escapeHtml(item.id)}" aria-label="Resume interview" title="Resume interview">Resume interview ${icon('arrow')}</button>` : ''}
    </li>`;
  }).join('')}</ul>`;
}
function accountDashboard() {
  const completed = state.interviews.filter(item => sessionPhase(item) === 'COMPLETED');
  const scores = completed.map(item => item.overall_score ?? item.score).filter(score => score != null);
  const average = scores.length ? `${Math.round(scores.reduce((total, score) => total + score, 0) / scores.length)}%` : '—';
  const stats = [
    ['Interviews completed', completed.length, 'check', 'mint'],
    ['Average score', average, 'chart', 'lavender'],
    ['Saved resumes', state.resumes.length, 'file', 'blue'],
    ['Job profiles', state.jobs.length, 'job', 'peach'],
  ];
  const name = state.user?.full_name?.trim().split(/\s+/)[0];
  const saved = getLatestResume();
  const role = state.user?.target_role;
  shell(`<main class="page dashboard-page">
    <header class="overview-heading">
      <div><h1>${name ? `Welcome back, ${escapeHtml(name)}` : 'Your interview workspace'}</h1><p class="subtle">Run a practice session and track how your answers improve.</p></div>
    </header>
    <section class="practice-hero">
      <div class="hero-content">
        <span class="hero-label">${waveMarkup()} Voice interview</span>
        <h2>Practice your next interview.</h2>
        <p>Get questions tailored to your resume and target role, then review feedback on your answers.</p>
        ${startPractice()}
      </div>
      ${orbitArtwork('dashboard-art')}
    </section>
    <section class="stat-grid" aria-label="Practice statistics">
      ${stats.map(([label, value, glyph, tone]) => `<article class="card stat-card">
        <span class="tile-icon ${tone}">${icon(glyph)}</span><strong>${value}</strong><span class="muted">${label}</span>
      </article>`).join('')}
    </section>
    <div class="dashboard-grid">
      <section class="card panel recent-panel">
        <header class="panel-heading"><h2>Recent interviews</h2><button type="button" class="btn btn-quiet" data-view="history">View history ${icon('arrow')}</button></header>
        ${state.interviews.length ? interviewRows(state.interviews.slice(0, 3)) : emptyState('No sessions yet', 'Your practice sessions and scores will appear here.') }
      </section>
      <section class="card panel">
        <header class="panel-heading"><h2>Practice setup</h2></header>
        <div class="setup-item"><span class="tile-icon">${icon('file')}</span><div><strong>Resume</strong><small>${escapeHtml(saved ? saved.original_filename : 'Upload a resume to get started')}</small></div></div>
        <div class="setup-item"><span class="tile-icon">${icon('target')}</span><div><strong>Target role</strong><small>${escapeHtml(role || 'Set your role for future interviews')}</small></div>
          <button class="btn btn-quiet" type="button" data-edit-role>${role ? 'Change role' : 'Set role'}</button>
        </div>
        <button class="btn btn-secondary setup-action" type="button" data-view="resume">${saved ? 'Review resume' : 'Add a resume'} ${icon('arrow')}</button>
      </section>
    </div>
  </main>`);
}
function accountHistory() {
  shell(`<main class="page">
    ${pageHeading('Interview history', 'Review past sessions and revisit your feedback.', startPractice())}
    <section class="card panel history-panel">
      ${state.interviews.length ? interviewRows(state.interviews, true) : emptyState('No interviews yet', 'Start a practice session to see your history.') }
    </section>
  </main>`);
}
function resumeReviewPage() {
  const selected = getLatestResume();
  shell(`<main class="page resume-review-page">
    ${pageHeading('Resume review', 'Practical, supportive suggestions to help your experience stand out.', `<button class="btn btn-primary" type="button" data-view="resume" ${selected ? 'data-replace-resume' : ''}>${selected ? 'Upload another resume' : 'Upload your resume'} ${icon('arrow')}</button>`)}
    ${selected ? `<section class="card panel">
      <div class="review-file"><h2>${escapeHtml(selected.original_filename)}</h2><p class="subtle">Your latest uploaded resume</p></div>
      <section class="resume-review" aria-labelledby="resume-review-title">
        <h3 id="resume-review-title">Suggestions for you</h3>
        <p class="muted">Based on the details in your resume. Only use suggestions that are accurate for your experience.</p>
        <div id="resume-review" data-resume-id="${escapeHtml(selected.id)}" aria-live="polite">${resumeReviewMarkup(selected)}</div>
      </section>
    </section>` : `<section class="card panel">${emptyState('Add a resume to get started', 'Upload a resume and we’ll suggest a few ways to make it stronger.', '<button class="btn btn-secondary" type="button" data-view="resume">Upload a resume</button>')}</section>`}
  </main>`);
  if (selected) watchResumeReview(selected.id);
}
function accountProfile() {
  const user = state.user || {};
  const currentResume = state.resumes[0] || null;
  const creditsText = state.creditBalance == null ? '—' : creditLabel(state.creditBalance);
  shell(`<main class="page settings-page">
    ${pageHeading('Settings', 'Manage your account, resume, and interview credits.')}
    <section class="card panel profile-card">
      <div class="profile-head">
        <span class="account-avatar">${escapeHtml(userInitials())}</span>
        <div><h2>${escapeHtml(user.full_name || 'Your account')}</h2><p class="subtle">${escapeHtml(user.email || '')}</p></div>
        <button class="btn btn-secondary" id="profile-logout" type="button">Sign out</button>
      </div>
      <div class="profile-row"><span class="tile-icon">${icon('file')}</span><div><strong>Saved resume</strong><small>${currentResume ? escapeHtml(currentResume.original_filename) : 'No resume uploaded'}</small></div>
        ${currentResume ? `<button class="btn btn-quiet" type="button" data-resume-remove="${escapeHtml(currentResume.id)}">Remove</button>` : '<button class="btn btn-secondary" type="button" data-view="resume">Upload resume</button>'}
      </div>
      <div class="profile-row"><span class="tile-icon">${icon('spark')}</span><div><strong>Interview credits</strong><small data-credit-balance>${creditsText}</small></div><button class="btn btn-secondary" type="button" data-buy>${user.is_guest ? 'Create an account' : 'View plans'}</button></div>
    </section>
    ${user.is_guest ? '' : `<section class="card panel">
      <h2>Account security</h2>
      <div class="profile-row">
        <span class="tile-icon">${icon('shield')}</span>
        <div><strong>Email address</strong><small>${user.email_verified ? 'Verified' : 'Verification pending'}</small></div>
        ${user.email && !user.email_verified ? '<button class="btn btn-secondary" type="button" id="profile-resend">Send verification code</button>' : ''}
      </div>
      ${state.authSession?.mfa_available ? `<div class="profile-row">
        <span class="tile-icon">${icon('shield')}</span>
        <div><strong>Authenticator app</strong><small>${user.totp_enabled ? 'Enabled' : state.authSession.admin_mfa_required ? 'Required for admin access' : 'Optional second step for sign-in'}</small></div>
        ${user.totp_enabled && state.authSession.admin_mfa_required ? '' : `<button class="btn btn-secondary" type="button" id="profile-mfa">${user.totp_enabled ? 'Disable authenticator' : 'Set up authenticator'}</button>`}
      </div>` : ''}
    </section>`}
    <section class="card panel"><h2>Privacy</h2><button class="btn btn-secondary" type="button" data-analytics-preferences>Privacy and analytics</button></section>
    <section class="card panel danger-zone"><div><h2>Remove practice data</h2><p class="subtle">Delete your uploaded resumes, saved jobs, interview history, and related usage logs.</p></div>
      <button class="btn btn-danger-quiet" id="profile-remove-data" type="button">Remove data</button>
    </section>
  </main>`);
}

function openAuthenticatorSettings() {
  const disabling = state.user.totp_enabled;
  const codeInput = '<div class="field"><label for="mfa-code">Authenticator code</label><input id="mfa-code" name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" required></div>';
  const panel = openDialog('mfa-settings', disabling ? 'Disable authenticator' : 'Set up your authenticator', `
    <form id="mfa-form">
      <div class="field"><label for="mfa-password">Current password</label><input id="mfa-password" name="password" type="password" autocomplete="current-password" maxlength="128" required></div>
      ${disabling ? codeInput : ''}
      <p class="form-error" role="alert"></p>
    </form>`,
  '<button class="btn btn-quiet" type="button" data-close-dialog>Cancel</button><button class="btn btn-primary" type="submit" form="mfa-form">Continue</button>');
  if (panel.dataset.bound) return;
  panel.dataset.bound = 'true';
  const form = panel.querySelector('form');
  const button = panel.querySelector('button[type="submit"]');
  let confirming = false;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const fields = new FormData(form);
    const error = form.querySelector('[role="alert"]');
    button.disabled = true;
    error.textContent = '';
    try {
      if (disabling) applySession(await authApi.disableMfa({ password: fields.get('password'), code: fields.get('code') }));
      else if (confirming) applySession(await authApi.confirmMfa(fields.get('code')));
      else {
        const setup = await authApi.setupMfa(fields.get('password'));
        if (!panel.isConnected) return;
        confirming = true;
        form.innerHTML = `
          <p>In your authenticator app, add a time-based account named InterviewAI with this setup key.</p>
          <p><code>${escapeHtml(setup.secret)}</code></p>${codeInput}<p class="form-error" role="alert"></p>`;
        button.textContent = 'Enable authenticator';
        form.querySelector('input').focus();
        return;
      }
      panel.close();
      render();
      showToast(disabling ? 'Authenticator disabled' : 'Authenticator enabled');
    } catch (failure) {
      error.textContent = normalizeApiError(failure);
    } finally {
      button.disabled = false;
    }
  });
}
async function loadUserData() {
  const token = getSessionMarker();
  if (!token) return;
  try {
    const [user, credits, resumes, jobs, interviews] = await Promise.all([userApi.profile(), userApi.credits(), resumeApi.list(), jobApi.list(), interviewApi.history()]);
    if (token !== getSessionMarker()) return;
    Object.assign(state, { user, resumes, jobs, interviews });
    updateCreditBalance(credits);
    if (!['auth', 'results', 'interview'].includes(state.view)) render();
  } catch (error) {
    if (token === getSessionMarker()) showToast('Could not load your account', normalizeApiError(error));
  }
}
function render() { ({ dashboard: accountDashboard, resume, setup, interview: realtimeLiveInterview, results: resultsFromApi, history: accountHistory, 'resume-review': resumeReviewPage, profile: accountProfile, auth }[state.view] || accountDashboard)(); }
function showLeaveWarning(nextView) {
  const dialog = openDialog('leave-warning-modal', 'Leave this interview?',
    '<p class="subtle">Your submitted answers are saved. The timer keeps running, and you can continue from History.</p>',
    '<button class="btn btn-secondary" data-close-dialog type="button" autofocus>Stay</button><button class="btn btn-danger" id="leave-interview" type="button">Leave interview</button>');
  dialog.querySelector('#leave-interview').onclick = () => {
    if (state.processingAnswer) return;
    interviewApi.leave(state.interviewId, AbortSignal.timeout?.(2500)).catch(() => {});
    cleanupRealtimeInterview();
    window.onbeforeunload = null;
    state.view = nextView;
    dialog.close();
    render();
    loadUserData();
  };
}

let timerId;
function startTimer() {
  clearInterval(timerId);
  if (state.timerEnded || state.interviewState === 'INTERVIEW_COMPLETE') return;
  timerId = setInterval(() => {
    if (state.view !== 'interview' || state.interviewState === 'INTERVIEW_COMPLETE') return clearInterval(timerId);
    state.timer = Math.max(0, Math.ceil((state.interviewDeadline - Date.now()) / 1000));
    document.querySelector('#timer').textContent = formatTime(state.timer);
    if (state.timer === 0 && !state.processingAnswer) {
      clearInterval(timerId);
      state.timerEnded = true;
      finishInterview(true);
    }
  }, 1000);
}
async function removeUserData() {
  const confirmed = window.confirm('This permanently removes your resumes, job contexts, interview history, and analytics from this account. Continue?');
  if (!confirmed) return;
  try {
    await userApi.removeData();
    Object.assign(state, {
      resumes: [], jobs: [], interviews: [], resume: null, resumeError: null, resumeReplacing: false,
      jobDescription: '', interviewId: null, currentQuestionId: null, remoteQuestion: null, interviewDraft: null,
    });
    if (state.user) state.user.target_role = null;
    render();
    showToast('Practice data removed');
    loadUserData();
  } catch (error) {
    showToast('Could not remove your data', normalizeApiError(error));
  }
}

function applySession(session) {
  state.user = session.user;
  state.authSession = session;
}

async function submitAuth(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const mode = state.authMode;
  const button = form.querySelector('#auth-submit');
  const error = form.querySelector('#auth-error');
  const message = form.querySelector('#auth-message');
  const values = new FormData(form);
  const email = values.get('email');
  const password = values.get('password');
  const code = values.get('code');
  const buttonLabel = button.textContent;
  button.disabled = true;
  if (mode === 'verify-code') {
    form.dataset.submitting = 'true';
    button.textContent = 'Verifying…';
  }
  error.textContent = '';
  message.textContent = '';
  try {
    if (mode === 'login') {
      applySession(await authApi.login({ email, password, ...(code ? { code } : {}) }));
      state.view = 'dashboard';
      window.history.replaceState({}, '', window.location.pathname);
      render();
      await loadUserData();
      return;
    }
    if (mode === 'register') {
      const result = await authApi.register({ email, password, full_name: values.get('name') });
      if (!form.isConnected) return;
      if (result.email_verification_token) {
        beginEmailVerification(email, { token: result.email_verification_token, timing: result.verification });
        return;
      }
      state.authMessage = result.message;
      state.authMode = 'login';
      render();
    } else if (mode === 'resend') {
      const result = await authApi.resend(email);
      if (form.isConnected) beginEmailVerification(email, { message: result.message, timing: result.verification });
    } else if (mode === 'forgot') {
      message.textContent = (await authApi.forgot(email)).message;
    } else if (mode === 'verify-code') {
      const pending = state.emailVerification;
      const address = pending.email || email;
      const digits = [...form.querySelectorAll('[data-email-digit]')].map(box => box.value).join('');
      const result = await authApi.verifyCode({ email: address, code: digits, verification_token: pending.token, ...(password ? { password } : {}) });
      if (!form.isConnected) return;
      window.history.replaceState({}, '', window.location.pathname + window.location.search);
      if (result.session) {
        applySession(result.session);
        state.emailVerification = null;
        state.authMode = 'login';
        state.authMessage = '';
        state.view = pending.returnView || 'dashboard';
        render();
        window.scrollTo(0, 0);
        showToast('Email verified');
        await loadUserData();
        return;
      }
      resetUserState();
      state.authMessage = 'Email verified. You can sign in now.';
      render();
      document.querySelector('#auth-email').value = address;
      document.querySelector('#auth-password').focus();
    } else {
      const verifying = mode === 'verify';
      if (verifying) await authApi.verify(state.emailActionToken, password);
      else await authApi.reset({ token: state.emailActionToken, password });
      state.emailActionToken = null;
      state.authMode = 'login';
      state.authMessage = verifying ? 'Email verified. You can sign in now.' : 'Password reset. Sign in with your new password.';
      render();
    }
  } catch (authError) {
    if (form.isConnected && mode === 'login' && authError.detail === 'Verify your email to continue') {
      beginEmailVerification(email);
      return;
    }
    if (form.isConnected && mode === 'verify-code' && ['expired_email_code', 'locked_email_code'].includes(authError.detail?.code)) {
      state.emailVerification.codeClosed = true;
    }
    error.textContent = normalizeApiError(authError);
    const passwordOption = form.querySelector('#verification-password');
    if (authError.status === 400 && passwordOption) passwordOption.hidden = false;
    const field = form.querySelector('#auth-mfa-field');
    if (field && authError.detail === 'Enter your authenticator code') {
      field.hidden = false;
      const input = field.querySelector('input');
      input.required = true;
      input.focus();
    }
  } finally {
    delete form.dataset.submitting;
    button.textContent = buttonLabel;
    const pending = mode === 'verify-code' ? state.emailVerification : null;
    button.disabled = Boolean(pending?.codeClosed || (pending?.expiresAt && Date.now() >= pending.expiresAt));
  }
}

function bindEmailVerification() {
  const form = document.querySelector('#auth-form');
  const resend = document.querySelector('#resend-email-code');
  if (!resend) return;
  const pending = state.emailVerification;
  const boxes = bindEmailCodeDigits(form);
  const status = form.querySelector('#email-code-time');
  const submit = form.querySelector('#auth-submit');
  const error = form.querySelector('#auth-error');
  const message = form.querySelector('#auth-message');
  const emailInput = form.querySelector('#auth-email');
  let sending = false;

  function updateTimer() {
    const now = Date.now();
    const expiry = Math.max(0, Math.ceil(((pending.expiresAt || now) - now) / 1000));
    const cooldown = Math.max(0, Math.ceil(((pending.resendAt || now) - now) / 1000));
    status.textContent = pending.expiresAt && !pending.codeClosed
      ? (expiry ? `Code expires in ${formatTime(expiry)}.` : 'This code has expired.') : '';
    submit.disabled = Boolean(form.dataset.submitting || pending.codeClosed || (pending.expiresAt && !expiry));
    resend.disabled = sending || Boolean(form.dataset.submitting) || cooldown > 0;
    resend.textContent = sending ? 'Sending…' : cooldown > 0 ? `Resend in ${formatTime(cooldown)}` : 'Resend code';
  }

  const timer = setInterval(() => {
    if (form.isConnected) updateTimer();
    else clearInterval(timer);
  }, 1000);
  updateTimer();

  form.querySelector('#verification-password')?.addEventListener('click', () => {
    const values = boxes.map(box => box.value);
    pending.token = null;
    render();
    document.querySelectorAll('[data-email-digit]').forEach((box, index) => { box.value = values[index]; });
    document.querySelector('#auth-password').focus();
  });
  resend.addEventListener('click', async () => {
    if (emailInput && !emailInput.reportValidity()) return;
    sending = true;
    updateTimer();
    error.textContent = '';
    message.textContent = '';
    try {
      const result = await authApi.resend(pending.email || emailInput.value);
      if (!form.isConnected) return;
      pending.codeClosed = false;
      setEmailVerificationTiming(pending, result.verification);
      message.textContent = result.message;
      boxes.forEach(box => { box.value = ''; });
      boxes[0].focus();
    } catch (failure) {
      if (failure.status === 429 && Number(failure.retryAfter) > 0) {
        pending.resendAt = Date.now() + Number(failure.retryAfter) * 1000;
      }
      error.textContent = normalizeApiError(failure);
    } finally {
      sending = false;
      if (form.isConnected) updateTimer();
    }
  });
}

function bindEvents() {
  document.querySelector('#try-guest')?.addEventListener('click', event => startGuest(event.currentTarget));
  bindEmailVerification();
  document.querySelectorAll('[data-convert-guest]').forEach(button => button.addEventListener('click', openGuestConversion));
  document.querySelectorAll('[data-analytics-preferences]').forEach(button => button.addEventListener('click', openAnalyticsPreferences));
  document.querySelector('#resume-review')?.addEventListener('click', event => {
    const button = event.target.closest('[data-retry-resume-review]');
    if (button) retryResumeReview(button);
  });
  document.querySelectorAll('[data-buy]').forEach(button => button.addEventListener('click', openBuyPanel));
  document.querySelectorAll('[data-feedback-id]').forEach(button => button.addEventListener('click', () => {
    state.interviewId = button.dataset.feedbackId;
    state.view = 'results';
    render();
  }));
  document.querySelectorAll('[data-resume-interview]').forEach(button => button.addEventListener('click', () => resumeInterview(button)));
  document.querySelector('#profile-logout')?.addEventListener('click', logout);
  document.querySelector('#profile-mfa')?.addEventListener('click', openAuthenticatorSettings);
  document.querySelector('#profile-resend')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    const email = state.user.email;
    const token = getSessionMarker();
    button.disabled = true;
    try {
      const result = await authApi.resend(email);
      if (state.view === 'profile' && token === getSessionMarker()) {
        beginEmailVerification(email, { message: result.message, timing: result.verification, returnView: 'profile' });
      }
    } catch (error) {
      showToast('Could not request verification', normalizeApiError(error));
    } finally {
      button.disabled = false;
    }
  });
  document.querySelector('#profile-remove-data')?.addEventListener('click', removeUserData);
  document.querySelector('#change-resume')?.addEventListener('click', () => {
    state.resumeReplacing = true;
    render();
    document.querySelector('#browse-resume')?.focus();
  });
  document.querySelector('#use-saved-resume')?.addEventListener('click', () => {
    if (state.resumeUploading) return;
    state.resumeReplacing = false;
    state.resumeError = null;
    render();
  });
  document.querySelectorAll('[data-resume-remove]').forEach(button => button.addEventListener('click', async () => {
    const id = button.dataset.resumeRemove;
    if (!id) return;
    try {
      await resumeApi.remove(id);
    } catch (error) {
      if (error.status !== 404) { showToast('Could not remove resume', normalizeApiError(error)); return; }
    }
    state.resumes = state.resumes.filter(item => item.id !== id);
    if (state.resume?.id === id) state.resume = null;
    render();
  }));
  document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => {
    const nextView = button.dataset.view;
    if (nextView === 'setup' && !canContinueToSetup()) return;
    if (state.view === 'interview' && nextView !== 'interview') {
      showLeaveWarning(nextView);
      return;
    }
    if (nextView === 'resume' && state.view !== 'resume' && !state.resumeUploading) {
      state.resumeReplacing = button.hasAttribute('data-replace-resume');
      state.resumeError = null;
    }
    if (nextView === 'setup' && state.view !== 'setup') analyticsApi.setupStarted().catch(() => {});
    state.view = nextView;
    window.onbeforeunload = null;
    render();
    const title = document.querySelector('main h1');
    if (title) { title.tabIndex = -1; title.focus({ preventScroll: true }); }
    window.scrollTo(0, 0);
  }));
  document.querySelectorAll('[data-option]').forEach(button => button.addEventListener('click', () => {
    const { option, value } = button.dataset;
    state[option] = value;
    render();
    [...document.querySelectorAll('[data-option]')].find(item => item.dataset.option === option && item.dataset.value === value)?.focus();
  }));
  const input = document.querySelector('#resume-input');
  const zone = document.querySelector('#upload-zone');
  if (input && zone) {
    document.querySelector('#browse-resume').addEventListener('click', () => input.click());
    input.addEventListener('change', () => handleFile(input.files[0]));
    for (const event of ['dragenter', 'dragover']) {
      zone.addEventListener(event, e => { e.preventDefault(); zone.classList.add('dragover'); });
    }
    zone.addEventListener('dragleave', () => zone.classList.remove('dragover'));
    zone.addEventListener('drop', event => {
      event.preventDefault();
      zone.classList.remove('dragover');
      handleFile(event.dataTransfer.files[0]);
    });
  }
  document.querySelectorAll('[data-auth-mode]').forEach(button => button.addEventListener('click', () => {
    if (state.authMode === 'verify-code') {
      const returnView = state.emailVerification?.returnView;
      if (returnView && state.user) state.view = returnView;
      state.emailVerification = null;
      window.history.replaceState({}, '', window.location.pathname + window.location.search);
    }
    state.authMode = button.dataset.authMode;
    state.authMessage = '';
    state.emailActionToken = null;
    render();
    document.querySelector('#auth-form input')?.focus();
  }));
  document.querySelector('#auth-form')?.addEventListener('submit', submitAuth);
  document.querySelector('[data-edit-role]')?.addEventListener('click', editTargetRole);
  document.querySelector('#description')?.addEventListener('input', event => { state.jobDescription = event.target.value; });
  const setupForm = document.querySelector('#interview-setup');
  if (setupForm) {
    const interviewType = state.type.toLowerCase().replace(/ interview$/, '');
    showInterviewerVoice(document.querySelector('#interviewer-voice'), interviewType);
    syncJobSetupValidation();
    setupForm.addEventListener('submit', event => { event.preventDefault(); prepareInterview(); });
  }
  document.querySelector('#camera-toggle')?.addEventListener('click', toggleCamera);
  document.querySelector('#speaker-toggle')?.addEventListener('click', () => {
    state.speaker = !state.speaker;
    if (!state.speaker) {
      state.textToSpeech?.stop();
      state.listeningAcknowledgments?.pause();
      if (state.interviewState === 'INTERVIEW_COMPLETE') return showInterviewResults();
      if (['AI_THINKING', 'AI_SPEAKING'].includes(state.interviewState)) beginListening();
    }
    updateRealtimeMediaUi();
  });
  document.querySelector('#retry-mic')?.addEventListener('click', toggleMicrophone);
  document.querySelector('#end-interview')?.addEventListener('click', showEndModal);
  bindInterviewAnswerEvents();
}

function bindInterviewAnswerEvents() {
  document.querySelector('#repeat-question')?.addEventListener('click', speakCurrentQuestion);
  document.querySelector('#skip-question')?.addEventListener('click', () => submitInterviewTurn('', true));
  document.querySelector('#submit-spoken-answer')?.addEventListener('click', () => submitRecordedAnswer());
  document.querySelector('#type-answer')?.addEventListener('click', () => activateTextInput(true));
  document.querySelector('#retry-voice-answer')?.addEventListener('click', () => {
    if (state.pendingRecording) submitRecordedAnswer();
    else if (state.transcript) submitInterviewTurn(state.transcript);
  });
  document.querySelector('#manual-answer-input')?.addEventListener('input', event => { state.answerDraft = event.target.value; });
  document.querySelector('#manual-answer')?.addEventListener('submit', event => { event.preventDefault(); submitTypedAnswer(); });
}
async function handleFile(file) {
  if (!file || state.resumeUploading) return;
  if (!/\.(pdf|docx)$/i.test(file.name)) {
    state.resumeError = 'Choose a PDF or DOCX file.';
    render();
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    state.resumeError = 'Choose a file no larger than 10 MB.';
    render();
    return;
  }
  const token = getSessionMarker();
  state.resumeUploading = true;
  state.resumeError = null;
  render();
  try {
    const uploaded = await resumeApi.upload(file);
    if (token !== getSessionMarker()) return;
    const { extracted_text, ...metadata } = uploaded;
    state.resumes = [metadata, ...state.resumes.filter(item => item.id !== metadata.id)];
    state.resume = uploaded;
    state.resumeReplacing = false;
  } catch (error) {
    if (error.status === 401) {
      resetUserState();
      render();
    } else if (token === getSessionMarker()) {
      state.resumeError = normalizeApiError(error, 'Could not upload the resume. Try again.');
    }
  } finally {
    if (token === getSessionMarker()) {
      state.resumeUploading = false;
      if (state.view === 'resume') {
        render();
        if (!state.resumeError) document.querySelector('[data-view="setup"]')?.focus();
      }
    }
  }
}

async function prepareInterview() {
  if (state.preparingInterview || !canContinueToSetup()) return;
  const token = getSessionMarker();
  if (!token || !state.user?.target_role) return;
  const options = {
    resume_id: getLatestResume().id,
    job_description: state.jobDescription,
    interview_type: state.type,
    language: state.language || 'en',
    difficulty: state.difficulty,
    duration_target_minutes: Number.parseInt(state.duration, 10),
  };
  state.preparingInterview = true;
  syncJobSetupValidation();
  const stillHere = () => state.view === 'setup' && token === getSessionMarker();
  try {
    const setup = JSON.stringify([state.user.target_role, options]);
    let id = state.interviewDraft?.token === token && state.interviewDraft.setup === setup ? state.interviewDraft.id : null;
    if (!id) {
      const interview = await requestWithTimeout(signal => interviewApi.create(options, signal));
      if (!stillHere()) return;
      id = interview.id;
      state.interviewDraft = { id, token, setup };
    }
    const started = await retryTransientInterviewRequest(() => requestWithTimeout(signal => interviewApi.start(id, signal)));
    if (!stillHere()) return;
    const question = started.current_question || await requestWithTimeout(signal => interviewApi.currentQuestion(id, signal));
    if (!stillHere()) return;
    state.interviewDraft = null;
    if (question) enterInterview(started, question);
    else {
      state.interviewId = id;
      showInterviewResults();
    }
  } catch (error) {
    if (!stillHere()) return;
    if (error.status === 404 || error.status === 409) state.interviewDraft = null;
    if (error.status === 402) openBuyPanel();
    else showToast('Interview setup failed', normalizeApiError(error));
  } finally {
    state.preparingInterview = false;
    if (state.view === 'setup') syncJobSetupValidation();
  }
}

function enterInterview(interview, question) {
  const duration = interview.duration_target_minutes;
  const hour = new Date().getHours();
  const welcomePeriod = hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening';
  const opening = question.question_number === 1;
  const interviewerName = interview.interviewer_name || INTERVIEWER_NAME;
  const language = interview.language || 'en';
  setActiveQuestion(question);
  Object.assign(state, {
    interviewId: interview.id, type: interview.interview_type, difficulty: interview.difficulty, duration: `${duration} min`,
    interviewSession: new AbortController(),
    interviewerVoice: interview.interviewer_voice, interviewerName, language,
    interviewDeadline: Date.parse(interview.expires_at) || Date.now() + duration * 60000,
    sttFallback: false, micPaused: false, timerEnded: false,
    welcomePeriod, welcomeQuestionId: opening ? question.id : null, welcomePending: opening,
    welcomeText: language === 'hi'
      ? `नमस्ते! मैं ${interviewerName} हूँ, InterviewAI से। जवाब पूरा होने पर थोड़ा रुकें।`
      : `Good ${welcomePeriod}! I'm ${interviewerName} from InterviewAI. Pause when you're done speaking and I'll move on automatically.`,
    interviewState: 'IDLE', view: 'interview',
  });
  window.scrollTo(0, 0);
  render();
  initializeRealtimeInterview();
}

async function resumeInterview(button) {
  if (state.preparingInterview) return;
  const id = button.dataset.resumeInterview;
  const token = getSessionMarker();
  const view = state.view;
  const stillHere = () => state.view === view && token === getSessionMarker();
  state.preparingInterview = true;
  button.disabled = true;
  try {
    let interview = await retryTransientInterviewRequest(() => requestWithTimeout(signal => interviewApi.get(id, signal)));
    if (!stillHere()) return;
    if (interview.status === 'IN_PROGRESS' && Date.parse(interview.expires_at) <= Date.now()) {
      interview = await retryTransientInterviewRequest(() => requestWithTimeout(signal => interviewApi.end(id, signal)));
    }
    if (interview.status === 'COMPLETED') {
      if (stillHere()) {
        state.interviewId = id;
        showInterviewResults();
      }
      return;
    }
    const question = interview.current_question || await requestWithTimeout(signal => interviewApi.currentQuestion(id, signal));
    if (!stillHere()) return;
    if (!question) {
      state.interviewId = id;
      showInterviewResults();
      return;
    }
    enterInterview(interview, question);
  } catch (error) {
    if (stillHere()) showToast('Could not resume interview', normalizeApiError(error));
  } finally {
    state.preparingInterview = false;
    button.disabled = false;
  }
}

async function finishInterview(expired = false) {
  if (state.view !== 'interview' || state.processingAnswer) return;
  const id = state.interviewId;
  const signal = state.interviewSession.signal;
  state.processingAnswer = true;
  pauseListening();
  state.textToSpeech?.stop();
  setRealtimeState('PROCESSING_ANSWER', expired ? 'Time is up. Saving interview…' : 'Saving interview…');
  try {
    const send = () => requestWithTimeout(request => interviewApi.end(id, request), INTERVIEW_REQUEST_TIMEOUT_MS, signal);
    await retryTransientInterviewRequest(send, signal);
    if (!signal.aborted) {
      document.querySelector('#end-dialog')?.close();
      showInterviewResults();
    }
  } catch (error) {
    if (signal.aborted) return;
    state.processingAnswer = false;
    if (expired) setRealtimeState('LISTENING', 'Time is up. End the interview to retry.');
    else beginListening();
    showToast('Could not save interview', normalizeApiError(error));
  }
}

function showEndModal() {
  if (state.processingAnswer || document.querySelector('#end-dialog')) return;
  const dialog = openDialog('end-dialog', 'End this interview?',
    '<p class="subtle">We’ll use your submitted answers to prepare feedback.</p>',
    '<button class="btn btn-secondary" id="cancel-end" type="button" data-close-dialog autofocus>Keep practicing</button><button class="btn btn-danger" id="confirm-end" type="button">End interview</button>');
  dialog.querySelector('#confirm-end').onclick = async event => {
    const button = event.currentTarget;
    const cancel = dialog.querySelector('#cancel-end');
    button.disabled = true;
    cancel.disabled = true;
    dialog.oncancel = event => event.preventDefault();
    button.textContent = 'Saving interview…';
    await finishInterview();
    if (dialog.open) {
      button.disabled = false;
      cancel.disabled = false;
      dialog.oncancel = null;
      button.textContent = 'End interview';
    }
  };
}
window.onbeforeunload = null;
const tabTitleAnimation = useTabTitleAnimation({
  nameResolver: () => state.user?.full_name,
});
window.addEventListener('beforeunload', tabTitleAnimation.cleanup);

function readEmailActionLink() {
  if (window.location.hash === '#email-verification') {
    state.emailActionToken = null;
    state.emailVerification ||= {};
    state.authMode = 'verify-code';
    state.authMessage = '';
    state.view = 'auth';
    return true;
  }
  const params = new URLSearchParams(window.location.hash.slice(1));
  const mode = params.has('verify-email') ? 'verify' : params.has('reset-password') ? 'reset' : null;
  if (!mode) return false;
  state.emailActionToken = params.get(mode === 'verify' ? 'verify-email' : 'reset-password');
  state.emailVerification = null;
  state.authMode = mode;
  state.view = 'auth';
  window.history.replaceState({}, '', window.location.pathname + window.location.search);
  return true;
}

window.addEventListener('interviewai:session-expired', () => {
  resetUserState();
  state.authMode = 'login';
  state.authMessage = 'Sign in to continue.';
  render();
});
window.addEventListener('hashchange', () => {
  if (!readEmailActionLink()) return;
  cleanupRealtimeInterview();
  window.onbeforeunload = null;
  render();
});

async function initializeApp() {
  if (readEmailActionLink() || window.location.hash === '#forgot-password') {
    if (window.location.hash === '#forgot-password') state.authMode = 'forgot';
    render();
    return;
  }
  try {
    applySession(await authApi.session());
    state.view = window.location.hash === '#security' ? 'profile' : 'dashboard';
  } catch (error) {
    if (error.status && error.status !== 401) state.authMessage = normalizeApiError(error);
  }
  render();
  await loadUserData();
}

initializeApp().then(() => analyticsApi.visit().catch(() => {})).catch(error => {
  console.error('Could not initialize InterviewAI', error);
  app.textContent = 'Could not open InterviewAI. Refresh the page to try again.';
});
