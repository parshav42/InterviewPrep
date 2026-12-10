import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect } from '@playwright/test';

import { loginSession, password, test } from './session-helpers.js';

function pdfFixture() {
  return Buffer.from('JVBERi0xLjcKJcK1wrYKCjEgMCBvYmoKPDwvVHlwZS9DYXRhbG9nL1BhZ2VzIDIgMCBSPj4KZW5kb2JqCgoyIDAgb2JqCjw8L1R5cGUvUGFnZXMvQ291bnQgMS9LaWRzWzQgMCBSXT4+CmVuZG9iagoKMyAwIG9iago8PC9Gb250PDwvaGVsdiA1IDAgUj4+Pj4KZW5kb2JqCgo0IDAgb2JqCjw8L1R5cGUvUGFnZS9NZWRpYUJveFswIDAgNTk1IDg0Ml0vUm90YXRlIDAvUmVzb3VyY2VzIDMgMCBSL1BhcmVudCAyIDAgUi9Db250ZW50c1s2IDAgUl0+PgplbmRvYmoKCjUgMCBvYmoKPDwvVHlwZS9Gb250L1N1YnR5cGUvVHlwZTEvQmFzZUZvbnQvSGVsdmV0aWNhL0VuY29kaW5nL1dpbkFuc2lFbmNvZGluZz4+CmVuZG9iagoKNiAwIG9iago8PC9MZW5ndGggMTA2L0ZpbHRlci9GbGF0ZURlY29kZT4+CnN0cmVhbQp42hWLMQpCQQxE+5wiNzDJJpO/IBaCjZ2QTiz3Y6GFjec3MszwGHj0oXORsnSU0zhTuN50eK7Xl1W5dr4ffUCx4JhdTUeYhORs2rBjmTj6H+muIT5NELnlf62daHcgTo+60qXoRj/3URnbCmVuZHN0cmVhbQplbmRvYmoKCnhyZWYKMCA3CjAwMDAwMDAwMDAgMDAwMDEgZiAKMDAwMDAwMDAxNiAwMDAwMCBuIAowMDAwMDAwMDYyIDAwMDAwIG4gCjAwMDAwMDAxMTQgMDAwMDAgbiAKMDAwMDAwMDE1NSAwMDAwMCBuIAowMDAwMDAwMjYyIDAwMDAwIG4gCjAwMDAwMDAzNTEgMDAwMDAgbiAKCnRyYWlsZXIKPDwvU2l6ZSA3L1Jvb3QgMSAwIFIvSURbPEMzOUNDMzhENURD MkIxQzJBNzQ3NjQ1Nzc5QzM5MDZBPjw5MkFEQkI1NUM4MkVDNDQ2OTlCQTFEQTUyOUFFRjU3Nz5dPj4Kc3RhcnR4cmVmCjUyNgolJUVPRgo='.replaceAll(' ', ''), 'base64');
}

async function mockVoiceSettings(page, overrides = {}) {
  await page.route(/\/api\/voice\/settings\?period=/, async route => {
    const settings = await route.fetch();
    await route.fulfill({ json: {
      ...await settings.json(), recorded_transcription_available: true, use_live_transcription: false, ...overrides,
    } });
  });
}

async function createStartedInterview(page, request, language = 'en') {
  const email = `e2e-voice-${crypto.randomUUID()}@example.com`;
  expect((await request.post('/api/auth/register', { data: { email, password, full_name: 'Voice Candidate' } })).status()).toBe(201);
  const headers = await loginSession(page.request, email);
  const resume = await (await request.post('/api/resumes/upload', { headers, multipart: {
    file: { name: 'resume.pdf', mimeType: 'application/pdf', buffer: pdfFixture() },
  } })).json();
  const interview = await (await request.post('/api/interviews', { headers, data: {
    resume_id: resume.id, interview_type: 'HR', difficulty: 'Beginner', duration_target_minutes: 5, language,
  } })).json();
  expect((await request.post(`/api/interviews/${interview.id}/start`, { headers })).ok()).toBeTruthy();
  return interview;
}

async function openStartedInterview(page) {
  await page.goto('/');
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'Resume interview' }).click();
}

test('fake-media authenticated interview flow', async ({ page, request }) => {
  await page.clock.install({ time: new Date() });
  const email = `e2e-${Date.now()}@example.com`;
  const register = await request.post('/api/auth/register', { data: { email, password, full_name: 'E2E Candidate' } });
  expect(register.status()).toBe(201);
  const headers = await loginSession(page.request, email);
  expect((await request.put('/api/user/target-role', { headers, data: { target_role: 'Backend Engineer' } })).ok()).toBeTruthy();
  const pageErrors = [];
  const answerRequests = [];
  const currentQuestionRequests = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  page.on('request', request => { if (request.url().includes('/answer') && request.method() === 'POST') answerRequests.push(request); });
  page.on('request', request => { if (request.url().endsWith('/questions/current')) currentQuestionRequests.push(request); });

  await mockVoiceSettings(page);
  await page.addInitScript(() => {
    AnalyserNode.prototype.getFloatTimeDomainData = samples => samples.fill(0);
    window.__mediaStreams = [];
    window.__unhandledRejections = [];
    window.addEventListener('unhandledrejection', event => window.__unhandledRejections.push(String(event.reason)));
    const originalGetUserMedia = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async constraints => {
      const stream = await originalGetUserMedia(constraints);
      window.__mediaStreams.push(stream);
      return stream;
    };
    window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
    const order = [];
    window.__voiceOrder = order;
    window.speechSynthesis.getVoices = () => [{ lang: 'en-US', name: 'Fake English' }];
    window.speechSynthesis.speak = utterance => {
      order.push('speak-called');
      window.__ttsCalls = (window.__ttsCalls || 0) + 1;
      (window.__ttsTexts || (window.__ttsTexts = [])).push(utterance.text);
      setTimeout(() => { order.push('speak-resolved'); utterance.onstart?.(); utterance.onend?.(); }, 50);
    };
    window.speechSynthesis.cancel = () => {};
    Object.defineProperty(window.speechSynthesis, 'speaking', { configurable: true, get: () => false });
    class FakeRecognition {
      constructor() { window.__recognition = this; }
      start() { window.__voiceOrder.push('recognition-start'); window.__recognitionStarted = true; this.onstart?.(); }
      stop() { this.onend?.(); }
    }
    window.SpeechRecognition = FakeRecognition;
    window.webkitSpeechRecognition = FakeRecognition;
  });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /Welcome back/ })).toBeVisible();

  await page.getByRole('button', { name: /Start new interview/ }).click();
  await page.locator('#resume-input').setInputFiles({ name: 'resume.pdf', mimeType: 'application/pdf', buffer: pdfFixture() });
  await expect(page.getByRole('region', { name: 'Extracted resume text' })).not.toBeEmpty();
  await expect(page.locator('#resume-review li').first()).toBeVisible();
  await page.getByRole('button', { name: /Continue to job setup/ }).click();
  await expect(page.locator('#interviewer-voice')).toHaveText('Satish Khoche (default)');
  await page.locator('#prepare-interview').click();
  await expect(page.locator('#user-video')).toBeVisible();
  const desktopViewport = page.viewportSize();
  await page.setViewportSize({ width: 768, height: 700 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(768);
  await page.setViewportSize(desktopViewport);
  const camera = await page.locator('#user-video').elementHandle();
  await expect(page.locator('.question-count')).toHaveText('Question 1');
  await expect(page.locator('#interview-welcome')).toContainText(/^Good (morning|afternoon|evening)!/);
  await expect(page.locator('#interview-welcome')).toContainText('Satish Khoche from InterviewAI');
  await expect(page.locator('#interview-welcome')).toContainText('move on automatically');
  await expect(page.locator('.interviewer-card h1')).toHaveText('Could you tell me a little about yourself?');
  await expect.poll(() => page.evaluate(() => window.__ttsCalls || 0)).toBeGreaterThan(0);
  await expect.poll(() => page.evaluate(() => window.__recognitionStarted)).toBe(true);
  await expect.poll(() => page.evaluate(() => typeof window.__recognition?.onresult)).toBe('function');
  expect(await page.evaluate(() => window.__voiceOrder.indexOf('speak-resolved') < window.__voiceOrder.indexOf('recognition-start'))).toBe(true);
  const questionOne = await page.locator('.interviewer-card h1').innerText();
  await page.evaluate(question => {
    window.__recognition.onresult?.({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: question } }] });
  }, questionOne);
  await expect(page.locator('#live-transcript-text')).not.toHaveText(questionOne);
  expect(answerRequests).toHaveLength(0);
  expect(await page.evaluate(() => window.__mediaStreams.some(stream => stream.getVideoTracks()[0]?.readyState === 'live'))).toBe(true);
  expect(await page.evaluate(() => window.__mediaStreams.some(stream => stream.getAudioTracks()[0]?.readyState === 'live'))).toBe(true);
  expect(await page.evaluate(() => window.__recognition !== undefined)).toBe(true);
  const answers = [
    'I am a backend developer interested in keeping production services reliable.',
    'I built a machine learning pipeline and measured its latency before release.',
  ];
  let uploads = 0;
  await page.route('**/api/voice/transcribe', async route => {
    const form = await new Response(route.request().postDataBuffer(), {
      headers: { 'content-type': route.request().headers()['content-type'] },
    }).formData();
    expect(form.get('audio').size).toBeGreaterThan(0);
    expect(form.get('language')).toBe('en');
    await route.fulfill({ json: { text: answers[uploads++], needs_review: false } });
  });
  for (let index = 0; index < answers.length; index += 1) {
    await expect(page.locator('#submit-spoken-answer')).toBeEnabled();
    const preview = 'This is a partial browser prediction.';
    await page.evaluate(text => {
      window.__recognition.onresult({ results: [{ isFinal: false, 0: { transcript: text } }] });
    }, preview);
    await expect(page.locator('#live-transcript-text')).toHaveText(preview);
    await page.clock.runFor(2600);
    expect(answerRequests).toHaveLength(index);
    expect(uploads).toBe(index);
    const answerResponse = page.waitForResponse(response => response.url().endsWith('/answer') && response.ok());
    await page.locator('#submit-spoken-answer').click();
    const response = await answerResponse;
    expect(response.request().postDataJSON().answer_text).toBe(answers[index]);
    await expect(page.locator('.question-count')).toHaveText(`Question ${index + 2}`);
    if (index === 0) {
      await expect(page.locator('.interviewer-card h1')).toContainText('production reliability');
      await expect(page.locator('.interviewer-card h1')).toContainText('Backend Engineer');
    }
  }
  await expect(page.getByLabel('Write your code')).toBeVisible();
  expect(await camera.evaluate(video => video === document.querySelector('#user-video'))).toBe(true);
  expect(currentQuestionRequests).toHaveLength(0);
  await expect(page.locator('#interview-welcome')).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => window.__ttsTexts.length)).toBe(3);
  const spokenQuestions = await page.evaluate(() => window.__ttsTexts);
  expect(new Set(spokenQuestions).size).toBe(spokenQuestions.length);
  await page.getByLabel('Write your code').fill('pass');
  await page.locator('#manual-answer-submit').click();
  await expect(page.locator('.question-count')).toHaveText('Question 4');
  const creditsBefore = await request.get('/api/user/credits', { headers });
  await mockVoiceSettings(page, { use_server_synthesis: true });
  const resumedAudio = page.waitForResponse(response => response.url().endsWith('/api/voice/synthesize'));
  await page.reload();
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'Resume interview' }).click();
  await expect(page.locator('.question-count')).toHaveText('Question 4');
  expect(currentQuestionRequests).toHaveLength(0);
  await expect(page.locator('#interview-welcome')).toHaveCount(0);
  const speech = await resumedAudio;
  expect(speech.ok()).toBeTruthy();
  expect(speech.request().postDataJSON()).toMatchObject({
    text: expect.stringContaining(await page.locator('.interviewer-card h1').innerText()),
    question_id: expect.any(String),
  });
  expect(await page.evaluate(() => window.__ttsCalls || 0)).toBe(0);
  expect(await (await request.get('/api/user/credits', { headers })).json()).toEqual(await creditsBefore.json());
  await page.getByRole('button', { name: 'End interview' }).click();
  await page.getByRole('button', { name: 'End interview' }).last().click();
  await expect(page.locator('.results-hero h2')).toHaveText('Interview complete');
  await expect(page.getByRole('heading', { name: 'Average answer scores' })).toBeVisible();
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'View feedback' }).click();
  await expect(page.locator('.results-hero h2')).toHaveText('Interview complete');
  expect(await page.evaluate(() => window.__mediaStreams.every(stream => stream.getTracks().every(track => track.readyState === 'ended')))).toBe(true);

  await page.getByRole('button', { name: /Practice again/ }).click();
  await page.getByRole('button', { name: /Continue to job setup/ }).click();
  await page.locator('#prepare-interview').click();
  await expect(page.locator('.question-count')).toHaveText('Question 1');
  await expect(page.locator('#live-transcript-text')).not.toContainText('partial browser prediction');
  await page.getByRole('button', { name: 'End interview', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'End interview' }).click();
  await expect(page.getByRole('button', { name: 'Interview credits and plans' })).toHaveText('3 credits');

  expect(pageErrors.filter(message => message.includes('ReferenceError'))).toEqual([]);
  expect(pageErrors).toEqual([]);
  expect(await page.evaluate(() => window.__unhandledRejections)).toEqual([]);
});

test('real speech survives a natural pause and a failed Whisper upload', async ({ page, request }) => {
  const interview = await createStartedInterview(page, request);
  await mockVoiceSettings(page, { use_live_transcription: true });
  const audio = readFileSync(join(__dirname, '../backend/tests/fixtures/voice/indian-english.ogg')).toString('base64');
  await page.addInitScript(base64 => {
    window.speechSynthesis.speak = utterance => {
      // No interview audio is captured while this playback is running.
      window.__trackEnabledDuringPlayback = window.__micTrack?.enabled;
      setTimeout(() => { utterance.onstart?.(); utterance.onend?.(); }, 50);
    };
    const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async constraints => {
      if (!constraints.audio) return original(constraints);
      window.__micConstraints = constraints.audio;
      const context = new AudioContext();
      await context.resume();
      const destination = context.createMediaStreamDestination();
      window.__micTrack = destination.stream.getAudioTracks()[0];
      const clip = await context.decodeAudioData(Uint8Array.from(atob(base64), char => char.charCodeAt(0)).buffer);
      window.__playSpeech = (times, pause) => {
        const start = context.currentTime + 0.1;
        for (let i = 0; i < times; i++) {
          const source = context.createBufferSource();
          source.buffer = clip;
          source.connect(destination);
          source.start(start + i * (clip.duration + pause));
        }
        window.__speechEnds = start + (times - 1) * (clip.duration + pause) + clip.duration;
      };
      window.__audioClock = () => context.currentTime;
      window.__playBackgroundNoise = () => {
        const fan = context.createOscillator();
        const level = context.createGain();
        level.gain.value = 0.025;
        fan.connect(level).connect(destination);
        fan.start();
        return fan;
      };
      return destination.stream;
    };
  }, audio);
  let sendPreview;
  await page.routeWebSocket('**/api/voice/transcribe/live', socket => {
    sendPreview = text => socket.send(JSON.stringify({ text, confidence: 0.99 }));
  });
  const uploads = [];
  const answerRequests = [];
  page.on('request', req => { if (req.url().endsWith('/answer')) answerRequests.push(req); });
  await page.route('**/api/voice/transcribe', async route => {
    const form = await new Response(route.request().postDataBuffer(), {
      headers: { 'content-type': route.request().headers()['content-type'] },
    }).formData();
    expect(form.get('interview_id')).toBe(interview.id);
    expect(form.has('speech_start_ms')).toBe(false);
    uploads.push(Buffer.from(await form.get('audio').arrayBuffer()));
    if (uploads.length === 1) {
      expect(await page.evaluate(() => window.__audioClock())).toBeGreaterThan(await page.evaluate(() => window.__speechEnds));
      await route.abort('failed');
    } else {
      await route.fulfill({ json: { text: 'Specific enthalpy of moist air. Specific enthalpy of moist air.', needs_review: false } });
    }
  });
  await openStartedInterview(page);
  await expect(page.locator('#stage-status')).toContainText('Recording');
  await page.getByRole('button', { name: 'Repeat question' }).click();
  await expect(page.locator('#stage-status')).toContainText('Recording');
  expect(await page.evaluate(() => window.__trackEnabledDuringPlayback)).toBe(false);
  expect(await page.evaluate(() => window.__micConstraints)).toMatchObject({
    channelCount: { ideal: 1 }, echoCancellation: true, noiseSuppression: true, autoGainControl: true,
  });
  await page.evaluate(() => { window.__fan = window.__playBackgroundNoise(); });
  await page.waitForTimeout(2300);
  expect(uploads).toHaveLength(0);
  await page.evaluate(() => {
    window.__fan.stop();
    window.__playSpeech(2, 1.55);
  });
  await expect(page.locator('#stage-status')).toContainText('Listening to your answer');
  await expect.poll(() => Boolean(sendPreview)).toBe(true);
  sendPreview('The Vosk prediction is still only a preview.');
  await expect(page.locator('#live-transcript-text')).toHaveText('The Vosk prediction is still only a preview.');
  expect(answerRequests).toHaveLength(0);
  await expect(page.getByRole('button', { name: 'Retry answer' })).toBeVisible({ timeout: 30000 });
  expect(uploads).toHaveLength(1);
  expect(answerRequests).toHaveLength(0);
  await page.getByRole('button', { name: 'Retry answer' }).click();
  await expect(page.locator('.question-count')).toHaveText('Question 2');
  expect(uploads).toHaveLength(2);
  expect(uploads[0].equals(uploads[1])).toBe(true);
  expect(answerRequests).toHaveLength(1);
  expect(answerRequests[0].postDataJSON().answer_text).toBe('Specific enthalpy of moist air. Specific enthalpy of moist air.');

  await expect(page.locator('#stage-status')).toContainText('Recording');
  await page.evaluate(() => window.__playSpeech(1, 0));
  await expect(page.locator('#stage-status')).toContainText('Listening to your answer');
  await page.evaluate(() => {
    window.__micTrack.stop();
    window.__micTrack.dispatchEvent(new Event('ended'));
  });
  await expect(page.locator('#stage-status')).toHaveText('Review your transcript before submitting.');
  expect(answerRequests).toHaveLength(1);
  await page.getByRole('button', { name: 'Edit transcript' }).click();
  await expect(page.getByLabel('Type your response')).toHaveValue('Specific enthalpy of moist air. Specific enthalpy of moist air.');
});

test('typed fallback, deadline, and practice data removal', async ({ page, request }) => {
  const email = `e2e-typed-${Date.now()}@example.com`;
  const registration = await request.post('/api/auth/register', { data: { email, password, full_name: 'Browser Candidate' } });
  expect(registration.status()).toBe(201);
  const headers = await loginSession(request, email);
  const upload = await request.post('/api/resumes/upload', { headers, multipart: { file: { name: 'resume.pdf', mimeType: 'application/pdf', buffer: pdfFixture() } } });
  expect(upload.status()).toBe(201);
  const resume = await upload.json();
  const draft = await request.post('/api/interviews', { headers, data: { resume_id: resume.id, interview_type: 'HR', difficulty: 'Beginner', duration_target_minutes: 5 } });
  expect(draft.status()).toBe(201);
  const { id } = await draft.json();
  const started = await request.post(`/api/interviews/${id}/start`, { headers });
  expect(started.ok()).toBeTruthy();
  const interview = await started.json();

  await mockVoiceSettings(page);
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('Denied for test', 'NotAllowedError'); };
    window.SpeechSynthesisUtterance = undefined;
  });
  await page.goto('/');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'Resume interview' }).click();
  await expect(page.locator('.question-count')).toHaveText('Question 1');
  await page.getByLabel('Type your response').fill('I enjoy helping teammates understand how to solve new problems.');
  await page.locator('#manual-answer-submit').click();
  await expect(page.locator('.question-count')).toHaveText('Question 2');

  await page.clock.setFixedTime(new Date(Date.parse(interview.expires_at) + 1000));
  await expect(page.locator('.results-hero h2')).toHaveText('Interview complete');
  await expect(page.getByRole('heading', { name: 'Average answer scores' })).toBeVisible();
  await page.getByRole('button', { name: 'Settings', exact: true }).click();
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: 'Remove data' }).click();
  await expect(page.getByText('Practice data removed')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await expect(page.getByText('No resume uploaded')).toBeVisible();
});

test('a pending microphone prompt does not block playback or retrying a saved typed answer', async ({ page, request }) => {
  const email = `e2e-pending-mic-${Date.now()}@example.com`;
  expect((await request.post('/api/auth/register', { data: { email, password, full_name: 'Browser Candidate' } })).status()).toBe(201);
  const headers = await loginSession(page.request, email);
  const resume = await (await request.post('/api/resumes/upload', { headers, multipart: {
    file: { name: 'resume.pdf', mimeType: 'application/pdf', buffer: pdfFixture() },
  } })).json();
  const interview = await (await request.post('/api/interviews', { headers, data: {
    resume_id: resume.id, interview_type: 'HR', difficulty: 'Beginner', duration_target_minutes: 5,
  } })).json();
  expect((await request.post(`/api/interviews/${interview.id}/start`, { headers })).ok()).toBeTruthy();

  await mockVoiceSettings(page);
  await page.addInitScript(() => {
    const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = constraints => constraints.audio ? new Promise(resolve => {
      window.__allowMicrophone = async () => {
        const stream = await original(constraints);
        resolve(stream);
        window.__lateMicrophone = stream;
      };
    }) : original(constraints);
    window.speechSynthesis.speak = utterance => setTimeout(() => { utterance.onstart?.(); utterance.onend?.(); }, 50);
  });
  const payloads = [];
  const savedAnswers = [];
  await page.route('**/api/interviews/*/answer', async route => {
    payloads.push(route.request().postDataJSON());
    const response = await route.fetch();
    expect(response.ok()).toBeTruthy();
    const answer = await response.json();
    savedAnswers.push(answer.answer_id);
    if (savedAnswers.length === 1) {
      await route.fulfill({ status: 502, json: { detail: 'Response lost after saving.' } });
    } else {
      await route.fulfill({ response });
    }
  });

  await page.goto('/');
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'Resume interview' }).click();
  await expect(page.locator('#stage-status')).toHaveText('Waiting for microphone access…');
  await page.getByRole('button', { name: 'Type answer' }).click();
  await page.getByLabel('Type your response').fill('Python.');
  await page.evaluate(() => window.__allowMicrophone());
  await expect.poll(() => page.evaluate(() => window.__lateMicrophone?.getAudioTracks()[0].readyState)).toBe('ended');
  await expect(page.getByLabel('Type your response')).toHaveValue('Python.');
  await page.locator('#manual-answer-submit').click();
  await expect(page.locator('.question-count')).toHaveText('Question 2');
  expect(payloads).toHaveLength(2);
  expect(payloads[0]).toEqual(payloads[1]);
  expect(savedAnswers[0]).toBe(savedAnswers[1]);
});

test('Hindi interview displays the spoken draft while the candidate is answering', async ({ page, request }) => {
  const email = `e2e-hindi-${Date.now()}@example.com`;
  expect((await request.post('/api/auth/register', { data: { email, password, full_name: 'Hindi Candidate' } })).status()).toBe(201);
  const headers = await loginSession(page.request, email);
  expect((await request.put('/api/user/target-role', { headers, data: { target_role: 'Backend Engineer' } })).ok()).toBeTruthy();
  await mockVoiceSettings(page);
  await page.addInitScript(() => {
    window.speechSynthesis.getVoices = () => [{ lang: 'hi-IN', name: 'Hindi test voice' }];
    window.speechSynthesis.speak = utterance => setTimeout(() => { utterance.onstart?.(); utterance.onend?.(); }, 50);
    window.SpeechRecognition = class {
      start() { window.__hindiRecognition = this; this.onstart?.(); }
      stop() {}
    };
  });
  await page.goto('/');
  await page.getByRole('button', { name: /Start new interview/ }).click();
  await page.locator('#resume-input').setInputFiles({ name: 'resume.pdf', mimeType: 'application/pdf', buffer: pdfFixture() });
  await page.getByRole('button', { name: /Continue to job setup/ }).click();
  await page.getByRole('button', { name: 'Hindi (हिन्दी)' }).click();
  const created = page.waitForResponse(response => response.url().endsWith('/api/interviews') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Start interview' }).click();
  expect((await (await created).json()).language).toBe('hi');
  await expect(page.locator('#interview-welcome')).toContainText('नमस्ते');
  await expect(page.locator('.interviewer-card h1')).toContainText('अपने बारे में');
  const draft = 'मैंने एक प्रोजेक्ट पर काम किया';
  await expect.poll(() => page.evaluate(() => window.__hindiRecognition?.lang)).toBe('hi-IN');
  await page.evaluate(transcript => window.__hindiRecognition.onresult({
    resultIndex: 0, results: [{ isFinal: false, 0: { transcript } }],
  }), draft);
  await expect(page.locator('#live-transcript-text')).toHaveText(draft);
  await expect(page.locator('.question-count')).toHaveText('Question 1');
});

test('Hindi Whisper answers wait for the final transcript and route uncertainty to review', async ({ page, request }) => {
  const interview = await createStartedInterview(page, request, 'hi');
  await mockVoiceSettings(page, { use_live_transcription: true });
  await page.addInitScript(() => {
    window.speechSynthesis.getVoices = () => [{ lang: 'hi-IN', name: 'Hindi test voice' }];
    window.speechSynthesis.speak = utterance => setTimeout(() => { utterance.onstart?.(); utterance.onend?.(); }, 50);
    let frame = 0;
    AnalyserNode.prototype.getFloatTimeDomainData = samples => {
      samples.fill(window.__speakingIntoMic ? (++frame % 2 ? 0.07 : 0.045) : 0);
    };
  });
  await page.routeWebSocket('**/api/voice/transcribe/live?language=hi', socket => {
    socket.onMessage(message => {
      if (typeof message !== 'string') socket.send(JSON.stringify({ partial_text: 'मैंने ए पी आई बनाई' }));
    });
  });
  let releaseUpload;
  const refined = 'मैंने एक REST API बनाई और उसकी जाँच की।';
  const answers = [];
  page.on('request', req => { if (req.url().endsWith('/answer')) answers.push(req); });
  await page.route('**/api/voice/transcribe', async route => {
    const form = await new Response(route.request().postDataBuffer(), {
      headers: { 'content-type': route.request().headers()['content-type'] },
    }).formData();
    expect(form.get('language')).toBe('hi');
    expect(form.get('interview_id')).toBe(interview.id);
    await new Promise(resolve => { releaseUpload = resolve; });
    await route.fulfill({ json: { text: refined, needs_review: true } });
  });
  await openStartedInterview(page);
  await expect(page.locator('#stage-status')).toContainText('Recording');
  await page.evaluate(() => { window.__speakingIntoMic = true; });
  await expect(page.locator('#live-transcript-text')).toHaveText('मैंने ए पी आई बनाई');
  await page.evaluate(() => { window.__speakingIntoMic = false; });
  await expect.poll(() => Boolean(releaseUpload)).toBe(true);
  expect(answers).toHaveLength(0);
  releaseUpload();
  await expect(page.locator('#stage-status')).toHaveText('Review your transcript before submitting.');
  expect(answers).toHaveLength(0);
  await page.getByRole('button', { name: 'Edit transcript' }).click();
  await expect(page.getByLabel('Type your response')).toHaveValue(refined);
  const edited = `${refined} मैंने टेस्ट भी लिखे।`;
  await page.getByLabel('Type your response').fill(edited);
  await page.locator('#manual-answer-submit').click();
  await expect(page.locator('.question-count')).toHaveText('Question 2');
  expect(answers).toHaveLength(1);
  expect(answers[0].postDataJSON().answer_text).toBe(edited);
});

test('admin sign-in, refresh, logout, and sign-in again', async ({ page, request }) => {
  await page.goto('/admin');
  await page.getByLabel('Email').fill('e2e-admin@example.com');
  await page.getByLabel('Password').fill(password);
  await page.getByLabel('Password').press('Enter');
  await expect(page.locator('#metrics')).toContainText('Total users');
  await expect(page.locator('#product-metrics')).toContainText('Unique visitors');
  const desktopViewport = page.viewportSize();
  await page.setViewportSize({ width: 320, height: 650 });
  const recentUsers = page.getByRole('region', { name: 'Recent users' });
  expect(await recentUsers.evaluate(table => table.scrollWidth > table.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await page.setViewportSize(desktopViewport);
  const filtering = page.waitForResponse(response => response.url().includes('/api/admin/product-analytics?') && response.ok());
  await page.getByRole('button', { name: 'Apply date filter' }).click();
  expect(new URL((await filtering).url()).searchParams.has('start')).toBe(true);
  const exportDownload = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export analytics CSV' }).click();
  expect((await exportDownload).suggestedFilename()).toBe('interviewai-product-analytics.csv');

  await page.getByRole('button', { name: 'View profile' }).first().click();
  await expect(page.getByRole('button', { name: 'Close', exact: true })).toBeVisible();
  const sessionCookie = (await page.context().cookies()).find(cookie => cookie.name === 'interviewai_session');
  expect(sessionCookie.httpOnly).toBe(true);
  expect(await page.evaluate(() => localStorage.getItem('interviewai_access_token'))).toBeNull();
  const refresh = page.waitForResponse(response => response.url().endsWith('/api/admin/dashboard'));
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  expect((await refresh).ok()).toBeTruthy();
  const logoutRequest = page.waitForResponse(response => response.url().endsWith('/api/auth/logout'));
  await page.getByRole('button', { name: 'Logout', exact: true }).click();
  expect((await logoutRequest).status()).toBe(204);
  expect((await request.get('/api/admin/dashboard', { headers: { Cookie: `${sessionCookie.name}=${sessionCookie.value}` } })).status()).toBe(401);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Admin dashboard' })).toBeVisible();
});

test('simulated checkout verifies payment and refreshes interview credits', async ({ page, request }) => {
  const email = 'e2e-checkout@example.com';
  const registration = await request.post('/api/auth/register', {
    data: { email, password, full_name: 'Checkout Candidate' },
  });
  expect(registration.status()).toBe(201);
  await loginSession(page.request, email);
  let paid = false;
  let scriptLoads = 0;
  await page.route('https://checkout.razorpay.com/v1/checkout.js', route => {
    scriptLoads++;
    return route.fulfill({
      contentType: 'application/javascript',
      body: `window.Razorpay = class {
        constructor(options) { this.options = options; }
        open() {
          this.options.handler({ razorpay_order_id: this.options.order_id, razorpay_payment_id: 'test_payment', razorpay_signature: 'test_signature' });
        }
      };`
    });
  });
  await page.route('**/api/payments/create-order', async route => {
    expect(route.request().headers()['x-csrf-token']).toMatch(/^[a-f0-9]{64}$/);
    expect(route.request().postDataJSON()).toEqual({ plan: 'starter' });
    await route.fulfill({ json: { key_id: 'test_key', amount_paise: 4900, order_id: 'test_order' } });
  });
  await page.route('**/api/payments/verify', async route => {
    expect(route.request().postDataJSON()).toEqual({
      razorpay_order_id: 'test_order', razorpay_payment_id: 'test_payment', razorpay_signature: 'test_signature',
    });
    paid = true;
    await route.fulfill({ json: { status: 'paid', balance_interviews: 6 } });
  });
  await page.route('**/api/user/credits', route => paid
    ? route.fulfill({ json: { balance_interviews: 6 } })
    : route.continue());
  await page.goto('/');
  const credits = page.getByRole('button', { name: 'Interview credits and plans' });
  await expect(credits).toHaveText('5 credits');
  expect(scriptLoads).toBe(0);
  await credits.click();
  await page.getByRole('button', { name: /1 interview/ }).click();
  await expect(credits).toHaveText('6 credits');
  expect(scriptLoads).toBe(1);
  await expect(page.getByText('Payment successful. Credits added.')).toBeVisible();
});

test('guest can practise, leave optional feedback, and keep history when creating an account', async ({ page }) => {
  await page.addInitScript(() => {
    const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = constraints => constraints.audio
      ? Promise.reject(new DOMException('Denied for test', 'NotAllowedError'))
      : original(constraints);
    window.speechSynthesis.speak = utterance => setTimeout(() => { utterance.onstart?.(); utterance.onend?.(); }, 10);
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Privacy & analytics' }).click();
  await expect(page.getByRole('dialog')).toContainText('Optional analytics are off.');
  await page.getByRole('button', { name: 'Allow analytics' }).click();
  await expect(page.getByRole('dialog')).toContainText('Optional analytics are on.');
  await page.getByRole('button', { name: 'Close', exact: true }).click();

  const guestResponse = page.waitForResponse(res => res.url().endsWith('/api/auth/guest'));
  await page.getByRole('button', { name: 'Continue as guest' }).click();
  const { user: guest } = await (await guestResponse).json();
  expect(guest.is_guest).toBe(true);
  expect(guest.email).toBeNull();
  const cookie = (await page.context().cookies()).find(item => item.name === 'interviewai_session');
  expect(cookie.httpOnly).toBe(true);

  await page.locator('#resume-input').setInputFiles({ name: 'resume.pdf', mimeType: 'application/pdf', buffer: pdfFixture() });
  await page.getByRole('button', { name: /Continue to job setup/ }).click();
  await page.getByRole('button', { name: 'Set role', exact: true }).click();
  await page.getByLabel('Job title').fill('Backend Engineer');
  await page.getByRole('button', { name: 'Save role' }).click();
  await page.getByRole('button', { name: 'Start interview' }).click();
  await page.getByLabel('Type your response').fill('I worked on a project that helped my team process releases.');
  await page.locator('#manual-answer-submit').click();
  await expect(page.locator('.question-count')).toHaveText('Question 2');

  await page.reload();
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'Resume interview' }).click();
  await expect(page.locator('.question-count')).toHaveText('Question 2');
  await page.getByRole('button', { name: 'End interview', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'End interview' }).click();
  const rating = page.getByRole('region', { name: 'How was your interview?' });
  await expect(rating).toBeVisible();
  await expect(page.locator('#product-feedback + #result-content')).toBeVisible();
  await expect(rating.getByRole('button')).toHaveCount(5);
  await expect(rating.getByRole('textbox')).toHaveCount(0);
  let ratingRequests = 0;
  await page.route('**/api/interviews/*/product-feedback', route => {
    expect(route.request().postDataJSON()).toEqual({ satisfaction: 5 });
    ratingRequests += 1;
    return ratingRequests === 1
      ? route.fulfill({ status: 503, json: { detail: 'Could not save your rating.' } })
      : route.continue();
  });
  const fiveStars = rating.getByRole('button', { name: '5 stars out of 5' });
  await fiveStars.click();
  await expect(rating.getByRole('alert')).toHaveText('Could not save your rating.');
  await fiveStars.press('Enter');
  await expect(rating.getByRole('status')).toHaveText('Thanks for sharing your feedback.');
  await expect(rating.getByRole('button')).toHaveCount(0);
  expect(ratingRequests).toBe(2);
  await expect(page.locator('.results-hero h2')).toHaveText('Interview complete');
  await expect(page.getByRole('heading', { name: 'Keep your interview results' })).toBeVisible();

  await page.getByRole('button', { name: 'Create an account' }).click();
  const form = page.getByRole('dialog');
  await form.getByLabel('Full name').fill('Converted Candidate');
  await form.getByLabel('Email').fill(`guest-convert-${Date.now()}@example.com`);
  await form.getByLabel('Password').fill(password);
  const converted = page.waitForResponse(res => res.url().endsWith('/api/auth/guest/convert') && res.ok());
  await form.getByRole('button', { name: 'Create account' }).click();
  const { user } = await (await converted).json();
  expect(user.id).toBe(guest.id);
  expect(user.is_guest).toBe(false);
  await expect(page.getByRole('heading', { name: 'Keep your interview results' })).toHaveCount(0);
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'View feedback' }).click();
  await expect(page.locator('.results-hero h2')).toHaveText('Interview complete');
  await expect(rating.getByRole('status')).toHaveText('Thanks for sharing your feedback.');
  await expect(rating.getByRole('button')).toHaveCount(0);
});
