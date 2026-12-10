import { expect } from '@playwright/test';

import { loginSession, password, test } from './session-helpers.js';

function pdfFixture() {
  return Buffer.from('JVBERi0xLjcKJcK1wrYKCjEgMCBvYmoKPDwvVHlwZS9DYXRhbG9nL1BhZ2VzIDIgMCBSPj4KZW5kb2JqCgoyIDAgb2JqCjw8L1R5cGUvUGFnZXMvQ291bnQgMS9LaWRzWzQgMCBSXT4+CmVuZG9iagoKMyAwIG9iago8PC9Gb250PDwvaGVsdiA1IDAgUj4+Pj4KZW5kb2JqCgo0IDAgb2JqCjw8L1R5cGUvUGFnZS9NZWRpYUJveFswIDAgNTk1IDg0Ml0vUm90YXRlIDAvUmVzb3VyY2VzIDMgMCBSL1BhcmVudCAyIDAgUi9Db250ZW50c1s2IDAgUl0+PgplbmRvYmoKCjUgMCBvYmoKPDwvVHlwZS9Gb250L1N1YnR5cGUvVHlwZTEvQmFzZUZvbnQvSGVsdmV0aWNhL0VuY29kaW5nL1dpbkFuc2lFbmNvZGluZz4+CmVuZG9iagoKNiAwIG9iago8PC9MZW5ndGggMTA2L0ZpbHRlci9GbGF0ZURlY29kZT4+CnN0cmVhbQp42hWLMQpCQQxE+5wiNzDJJpO/IBaCjZ2QTiz3Y6GFjec3MszwGHj0oXORsnSU0zhTuN50eK7Xl1W5dr4ffUCx4JhdTUeYhORs2rBjmTj6H+muIT5NELnlf62daHcgTo+60qXoRj/3URnbCmVuZHN0cmVhbQplbmRvYmoKCnhyZWYKMCA3CjAwMDAwMDAwMDAgMDAwMDEgZiAKMDAwMDAwMDAxNiAwMDAwMCBuIAowMDAwMDAwMDYyIDAwMDAwIG4gCjAwMDAwMDAxMTQgMDAwMDAgbiAKMDAwMDAwMDE1NSAwMDAwMCBuIAowMDAwMDAwMjYyIDAwMDAwIG4gCjAwMDAwMDAzNTEgMDAwMDAgbiAKCnRyYWlsZXIKPDwvU2l6ZSA3L1Jvb3QgMSAwIFIvSURbPEMzOUNDMzhENURD MkIxQzJBNzQ3NjQ1Nzc5QzM5MDZBPjw5MkFEQkI1NUM4MkVDNDQ2OTlCQTFEQTUyOUFFRjU3Nz5dPj4Kc3RhcnR4cmVmCjUyNgolJUVPRgo='.replaceAll(' ', ''), 'base64');
}

test('fake-media authenticated interview flow', async ({ page, request }) => {
  await page.clock.install({ time: new Date() });
  const email = `e2e-${Date.now()}@example.com`;
  const register = await request.post('/api/auth/register', { data: { email, password, full_name: 'E2E Candidate' } });
  expect(register.status()).toBe(201);
  const headers = await loginSession(page.request, email);
  expect((await request.put('/api/user/target-role', { headers, data: { target_role: 'Backend Engineer' } })).ok()).toBeTruthy();
  const pageErrors = [];
  const consoleMessages = [];
  const answerRequests = [];
  const currentQuestionRequests = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  page.on('console', message => consoleMessages.push(message.text()));
  page.on('request', request => { if (request.url().includes('/answer') && request.method() === 'POST') answerRequests.push(request); });
  page.on('request', request => { if (request.url().endsWith('/questions/current')) currentQuestionRequests.push(request); });

  await page.addInitScript(() => {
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
    const playAudio = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      if (this.tagName === 'AUDIO' && this.volume === 0.25) {
        window.__acknowledgments = (window.__acknowledgments || 0) + 1;
        return Promise.resolve();
      }
      return playAudio.call(this);
    };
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
  const camera = await page.locator('#user-video').elementHandle();
  await expect(page.locator('.question-count')).toHaveText('Question 1');
  await expect(page.locator('#interview-welcome')).toContainText(/^Good (morning|afternoon|evening)!/);
  await expect(page.locator('#interview-welcome')).toContainText('Satish Khoche from InterviewAI');
  await expect(page.locator('#interview-welcome')).toContainText('move on automatically');
  await expect(page.getByRole('button', { name: 'Submit answer', exact: true })).toBeHidden();
  await expect(page.locator('.interviewer-card h1')).toHaveText('Could you tell me a little about yourself?');
  await expect.poll(() => page.evaluate(() => window.__ttsCalls || 0)).toBeGreaterThan(0);
  await expect.poll(() => page.evaluate(() => window.__recognitionStarted)).toBe(true);
  await expect.poll(() => page.evaluate(() => typeof window.__recognition?.onresult)).toBe('function');
  expect(await page.evaluate(() => window.__voiceOrder.indexOf('speak-resolved') < window.__voiceOrder.indexOf('recognition-start'))).toBe(true);
  const questionOne = await page.locator('.interviewer-card h1').innerText();
  await page.evaluate(question => {
    window.__recognition.onresult?.({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: question } }] });
  }, questionOne);
  await expect.poll(() => consoleMessages.includes('[echo-filter] discarded STT result matching question')).toBe(true);
  expect(answerRequests).toHaveLength(0);
  expect(await page.evaluate(() => window.__mediaStreams.some(stream => stream.getVideoTracks()[0]?.readyState === 'live'))).toBe(true);
  expect(await page.evaluate(() => window.__mediaStreams.some(stream => stream.getAudioTracks()[0]?.readyState === 'live'))).toBe(true);
  expect(await page.evaluate(() => window.__recognition !== undefined)).toBe(true);
  const answers = [
    'I am a backend developer interested in keeping production services reliable.',
    'I built a machine learning pipeline and measured its latency before release.',
  ];
  const clip = page.waitForResponse(response => response.url().endsWith('/api/voice/synthesize')
    && response.request().postDataJSON()?.text === 'Mm-hmm.');
  const recognize = (transcript, isFinal = false) => page.evaluate(({ transcript, isFinal }) => {
    window.__recognition.onresult?.({ resultIndex: 0, results: [{ isFinal, 0: { transcript } }] });
  }, { transcript, isFinal });
  await page.clock.pauseAt(new Date(await page.evaluate(() => Date.now() + 100)));
  await recognize(answers[0]);
  expect((await clip).ok()).toBeTruthy();
  expect(await page.evaluate(() => window.__acknowledgments || 0)).toBe(0);
  for (let index = 0; index < 6; index += 1) {
    await page.clock.runFor(900);
    await recognize(answers[0]);
  }
  await page.clock.runFor(300);
  await expect.poll(() => page.evaluate(() => window.__acknowledgments || 0)).toBe(1);
  await recognize('Mm-hmm.', true);
  await expect(page.locator('#live-transcript-text')).toHaveText(answers[0]);
  expect(answerRequests).toHaveLength(0);
  await page.clock.resume();

  for (let index = 0; index < answers.length; index += 1) {
    await expect(page.locator('#stage-status')).toContainText('Listening');
    const answerResponse = page.waitForResponse(response => response.url().includes('/answer') && response.request().method() === 'POST', { timeout: 10000 });
    await recognize(answers[index], index !== 1);
    const response = await answerResponse;
    expect(response.ok()).toBeTruthy();
    expect(response.request().postDataJSON().answer_text).toBe(answers[index]);
    await expect(page.locator('.question-count')).toHaveText(`Question ${index + 2}`);
    if (index === 0) {
      await expect(page.locator('.interviewer-card h1')).toContainText('production reliability');
      await expect(page.locator('.interviewer-card h1')).toContainText('one experience');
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
  await page.route(/\/api\/voice\/settings\?period=/, async route => {
    const settings = await route.fetch();
    await route.fulfill({ json: { ...await settings.json(), use_server_synthesis: true } });
  });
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

  expect(pageErrors.filter(message => message.includes('ReferenceError'))).toEqual([]);
  expect(pageErrors).toEqual([]);
  expect(await page.evaluate(() => window.__unhandledRejections)).toEqual([]);
  console.log(JSON.stringify({ spokenQuestions, echoDiscarded: consoleMessages.includes('[echo-filter] discarded STT result matching question') }));
});

test('question playback and microphone recording recover from browser speech failures', async ({ page, request }) => {
  await page.clock.install({ time: new Date() });
  const email = `e2e-audio-${Date.now()}@example.com`;
  const registration = await request.post('/api/auth/register', {
    data: { email, password, full_name: 'Voice Candidate' },
  });
  expect(registration.status()).toBe(201);
  const headers = await loginSession(page.request, email);
  const upload = await request.post('/api/resumes/upload', { headers, multipart: {
    file: { name: 'resume.pdf', mimeType: 'application/pdf', buffer: pdfFixture() },
  } });
  expect(upload.status()).toBe(201);
  const resume = await upload.json();
  const draft = await request.post('/api/interviews', { headers, data: {
    resume_id: resume.id, interview_type: 'HR', difficulty: 'Beginner', duration_target_minutes: 5,
  } });
  expect(draft.status()).toBe(201);
  const { id } = await draft.json();
  expect((await request.post(`/api/interviews/${id}/start`, { headers })).ok()).toBeTruthy();

  await page.addInitScript(() => {
    window.speechSynthesis.speak = utterance => setTimeout(() => utterance.onerror?.({ error: 'synthesis-failed' }), 0);
    window.SpeechRecognition = class {
      start() { setTimeout(() => this.onerror?.({ error: 'network' }), 0); }
      stop() {}
    };
    window.__speakingIntoMic = false;
    window.__steadyMicNoise = false;
    let voiceFrame = 0;
    AnalyserNode.prototype.getFloatTimeDomainData = samples => {
      const voiceLevel = ++voiceFrame % 2 ? 0.07 : 0.045;
      samples.fill(window.__speakingIntoMic ? voiceLevel : window.__steadyMicNoise ? 0.025 : 0);
    };
    const play = HTMLMediaElement.prototype.play;
    const stopRecorder = MediaRecorder.prototype.stop;
    MediaRecorder.prototype.stop = function () {
      window.__recordingStoppedAt = performance.now();
      return stopRecorder.call(this);
    };
    let blocked = false;
    HTMLMediaElement.prototype.play = function () {
      if (this.tagName === 'AUDIO') {
        if (this.volume === 0.25) {
          window.__recordedAcknowledgments = (window.__recordedAcknowledgments || 0) + 1;
          return Promise.resolve();
        }
        if (!blocked) {
          blocked = true;
          return Promise.reject(new DOMException('Playback needs a gesture', 'NotAllowedError'));
        }
        this.playbackRate = 4;
      }
      return play.call(this);
    };
  });
  const answer = 'I build and test systems that help my team deliver projects on time.';
  const liveAnswer = 'I take ownership of releases and share progress with my team.';
  const audioUploads = [];
  const liveChunks = [];
  let liveConnections = 0;
  let liveAvailable = false;
  let releaseSlowUpload;
  let sendPreview;
  await page.routeWebSocket('**/api/voice/transcribe/live', socket => {
    liveConnections += 1;
    if (!liveAvailable) {
      socket.close();
      return;
    }
    sendPreview = text => socket.send(JSON.stringify({ partial_text: text }));
    socket.onMessage(message => {
      if (message === 'finish') {
        const turn = liveConnections;
        if (turn === 2) {
          socket.send(JSON.stringify({ text: liveAnswer, confidence: 0.95 }));
        } else if (turn === 3) {
          socket.send(JSON.stringify({ processed_bytes: 16000 }));
        } else if (turn === 4) {
          socket.send(JSON.stringify({ text: 'I write down what we agreed', confidence: 0.55 }));
        }
      } else liveChunks.push(message);
    });
  });
  await page.route('**/api/voice/transcribe', async route => {
    audioUploads.push(route.request().postDataBuffer());
    if (audioUploads.length === 1) {
      await route.fulfill({ status: 503, json: { detail: 'Could not transcribe your recording. Please retry.' } });
    } else {
      if (audioUploads.length === 3) await new Promise(resolve => { releaseSlowUpload = resolve; });
      await route.fulfill({ json: { text: answer } });
    }
  });
  const questionAudio = page.waitForResponse(response => response.url().endsWith('/api/voice/synthesize'));
  await page.goto('/');
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'Resume interview' }).click();
  const synthesis = await questionAudio;
  expect(synthesis.ok()).toBeTruthy();
  expect(synthesis.request().method()).toBe('POST');
  expect(synthesis.headers()['content-type']).toBe('audio/wav');
  expect(Number(synthesis.headers()['content-length'])).toBeGreaterThan(44);
  await expect(page.getByText('Select Repeat question to enable playback.')).toBeVisible();
  await page.getByRole('button', { name: 'Repeat question' }).click();
  await expect(page.locator('#stage-status')).toHaveText('AI is speaking...');
  await expect(page.locator('#stage-status')).toContainText('submit automatically');
  await expect(page.getByLabel('Type your response')).toBeHidden();
  await expect(page.getByRole('button', { name: 'Submit answer', exact: true })).toBeHidden();
  await expect(page.getByRole('button', { name: 'Microphone' })).toHaveAttribute('aria-pressed', 'true');
  await page.clock.fastForward(61000);
  expect(audioUploads).toHaveLength(0);
  expect(liveConnections).toBe(0);
  await expect(page.locator('.question-count')).toHaveText('Question 1');
  await page.evaluate(() => { window.__speakingIntoMic = true; });
  await expect(page.locator('#stage-status')).toContainText('Listening to your answer');
  await expect.poll(() => liveConnections).toBe(1);
  const answered = page.waitForResponse(response => response.url().endsWith('/answer') && response.request().method() === 'POST');
  liveAvailable = true;
  await page.evaluate(() => { window.__speakingIntoMic = false; });
  const response = await answered;
  expect(response.ok(), await response.text()).toBeTruthy();
  expect(response.request().postDataJSON().answer_text).toBe(answer);
  expect(audioUploads).toHaveLength(2);
  expect(audioUploads[0].includes('Content-Type: audio/webm')).toBeTruthy();
  expect(audioUploads[0].includes('name="speech_start_ms"')).toBeTruthy();
  expect(audioUploads[0].length).toBeGreaterThan(500);
  expect(audioUploads[1].length).toBe(audioUploads[0].length);
  await expect(page.locator('.question-count')).toHaveText('Question 2');

  await expect(page.locator('#stage-status')).toContainText('submit automatically');
  const chunksBeforeSpeaking = liveChunks.length;
  await page.evaluate(() => { window.__speakingIntoMic = true; });
  await expect(page.locator('#stage-status')).toContainText('Listening to your answer');
  await expect.poll(() => liveChunks.length).toBeGreaterThan(chunksBeforeSpeaking);
  sendPreview('I take ownership');
  await expect(page.locator('#live-transcript-text')).toHaveText('I take ownership');
  sendPreview('I take ownership of releases');
  await expect(page.locator('#live-transcript-text')).toHaveText('I take ownership of releases');
  await expect(page.locator('.question-count')).toHaveText('Question 2');
  expect(audioUploads).toHaveLength(2);
  await page.clock.runFor(5300);
  expect(await page.evaluate(() => window.__recordedAcknowledgments || 0)).toBe(0);
  const liveAnswered = page.waitForResponse(response => response.url().endsWith('/answer') && response.request().method() === 'POST', { timeout: 20000 });
  await page.evaluate(() => {
    window.__steadyMicNoise = true;
    window.__speakingIntoMic = false;
  });
  await expect.poll(() => page.evaluate(() => window.__recordedAcknowledgments || 0)).toBe(1);
  const liveResponse = await liveAnswered;
  expect(liveResponse.ok(), await liveResponse.text()).toBeTruthy();
  expect(liveResponse.request().postDataJSON().answer_text).toBe(liveAnswer);
  expect(audioUploads).toHaveLength(2);
  await expect(page.locator('.question-count')).toHaveText('Question 3');

  await expect(page.locator('#stage-status')).toContainText('submit automatically');
  await page.evaluate(() => { window.__speakingIntoMic = true; });
  await expect(page.locator('#stage-status')).toContainText('Listening to your answer');
  await expect.poll(() => liveConnections).toBe(3);
  await page.evaluate(() => { window.__speakingIntoMic = false; });
  await expect.poll(() => Boolean(releaseSlowUpload)).toBe(true);
  expect(await page.evaluate(() => performance.now() - window.__recordingStoppedAt)).toBeLessThan(5000);
  await expect(page.locator('#stage-status')).toHaveText('Transcribing the saved recording…');
  const recoveredAnswer = page.waitForResponse(response => response.url().endsWith('/answer') && response.request().method() === 'POST');
  releaseSlowUpload();
  expect((await recoveredAnswer).ok()).toBeTruthy();
  await expect(page.locator('.question-count')).toHaveText('Question 4');

  await expect(page.locator('#stage-status')).toContainText('submit automatically');
  await page.evaluate(() => { window.__speakingIntoMic = true; });
  await expect(page.locator('#stage-status')).toContainText('Listening to your answer');
  await expect.poll(() => liveConnections).toBe(4);
  const savedPreview = 'I write down what we agreed';
  sendPreview(savedPreview);
  await expect(page.locator('#live-transcript-text')).toHaveText(savedPreview);
  await page.evaluate(() => { window.__speakingIntoMic = false; });
  await expect(page.locator('#stage-status')).toHaveText('Your transcript is ready to review.');
  await expect(page.locator('#live-transcript-text')).toHaveText(savedPreview);
  await page.getByRole('button', { name: 'Edit transcript' }).click();
  const manualAnswer = 'I write down what the team agreed to and follow up when the work is done.';
  await expect(page.getByLabel('Type your response')).toHaveValue(savedPreview);
  await page.getByLabel('Type your response').fill(manualAnswer);
  const typed = page.waitForResponse(response => response.url().endsWith('/answer') && response.request().method() === 'POST');
  await page.locator('#manual-answer-submit').click();
  const typedResponse = await typed;
  expect(typedResponse.ok(), await typedResponse.text()).toBeTruthy();
  expect(typedResponse.request().postDataJSON().answer_text).toBe(manualAnswer);
  expect(audioUploads).toHaveLength(3);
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

test('Hindi recording refinement can finish while the live stream stalls', async ({ page, request }) => {
  const email = `e2e-refinement-${Date.now()}@example.com`;
  expect((await request.post('/api/auth/register', { data: { email, password, full_name: 'Hindi Candidate' } })).status()).toBe(201);
  const headers = await loginSession(page.request, email);
  const resume = await (await request.post('/api/resumes/upload', { headers, multipart: {
    file: { name: 'resume.pdf', mimeType: 'application/pdf', buffer: pdfFixture() },
  } })).json();
  const interview = await (await request.post('/api/interviews', { headers, data: {
    resume_id: resume.id, interview_type: 'HR', difficulty: 'Beginner', duration_target_minutes: 5, language: 'hi',
  } })).json();
  expect((await request.post(`/api/interviews/${interview.id}/start`, { headers })).ok()).toBeTruthy();

  await page.addInitScript(() => {
    window.speechSynthesis.getVoices = () => [{ lang: 'hi-IN', name: 'Hindi test voice' }];
    window.speechSynthesis.speak = utterance => setTimeout(() => { utterance.onstart?.(); utterance.onend?.(); }, 50);
    let frame = 0;
    AnalyserNode.prototype.getFloatTimeDomainData = samples => {
      samples.fill(window.__speakingIntoMic ? (++frame % 2 ? 0.07 : 0.045) : 0);
    };
    const stop = MediaRecorder.prototype.stop;
    MediaRecorder.prototype.stop = function () {
      window.__recordingStoppedAt = performance.now();
      return stop.call(this);
    };
  });
  await page.route(/\/api\/voice\/settings\?period=/, async route => {
    const response = await route.fetch();
    await route.fulfill({ json: { ...await response.json(), refine_recorded_transcription: true } });
  });
  await page.routeWebSocket('**/api/voice/transcribe/live?language=hi', socket => {
    socket.onMessage(message => {
      if (typeof message !== 'string') socket.send(JSON.stringify({ partial_text: 'मैंने ए पी आई बनाई' }));
    });
  });
  const refined = 'मैंने एक REST API बनाई और उसकी जाँच की।';
  await page.route('**/api/voice/transcribe', async route => {
    const body = route.request().postData();
    expect(body).toContain('name="refine"');
    expect(body).toContain('name="language"');
    await route.fulfill({ json: { text: refined } });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await page.getByRole('button', { name: 'Resume interview' }).click();
  await expect(page.locator('#stage-status')).toContainText('submit automatically');
  await page.evaluate(() => { window.__speakingIntoMic = true; });
  await expect(page.locator('#live-transcript-text')).toHaveText('मैंने ए पी आई बनाई');
  const answer = page.waitForRequest(request => request.url().endsWith('/answer') && request.method() === 'POST');
  await page.evaluate(() => { window.__speakingIntoMic = false; });
  expect((await answer).postDataJSON().answer_text).toBe(refined);
  expect(await page.evaluate(() => performance.now() - window.__recordingStoppedAt)).toBeLessThan(2500);
});

test('admin sign-in, refresh, logout, and sign-in again', async ({ page, request }) => {
  await page.goto('/admin');
  await page.getByLabel('Email').fill('e2e-admin@example.com');
  await page.getByLabel('Password').fill(password);
  await page.getByLabel('Password').press('Enter');
  await expect(page.locator('#metrics')).toContainText('Total users');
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
