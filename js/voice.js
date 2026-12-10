import { voiceApi } from './api.js?v=workspace-21';

const SPEECH_TAIL_DELAY_MS = 280;
const SPEECH_START_TIMEOUT_MS = 2500;
const QUESTION_AUDIO_REQUEST_TIMEOUT_MS = 5000;
const RECORDING_FINALIZE_TIMEOUT_MS = 4000;
const MAX_RECORDING_MS = 298000;
const SPEECH_SAMPLE_MS = 50;
const MIN_SPEECH_FRAMES = 3;
const STEADY_SOUND_MS = 350;
const LIVE_TRANSCRIPTION_PRE_ROLL_CHUNKS = 8;
const ACKNOWLEDGMENT_MIN_SPEECH_MS = 5000;
const ACKNOWLEDGMENT_MAX_PLAYBACK_MS = 750;
const ACKNOWLEDGMENTS = [
  { text: 'Mm-hmm.' },
  { text: 'Okay.' },
];
const HINDI_ACKNOWLEDGMENTS = [
  { text: 'हम्म।' },
  { text: 'ठीक है।' },
];

export class BrowserTextToSpeechProvider {
  constructor(language = 'en') {
    this.language = language;
    this.synthesis = window.speechSynthesis;
    this.preferServer = !this.synthesis || !window.SpeechSynthesisUtterance;
    this.playbackId = 0;
  }

  get available() {
    return this.browserAvailable || typeof window.Audio === 'function';
  }

  get browserAvailable() {
    return Boolean(this.synthesis && window.SpeechSynthesisUtterance);
  }

  async serverSpeak(text, playbackId, { onStart, onEnd, onError, questionId, interviewId }) {
    let audio;
    const isCurrent = () => this.playbackId === playbackId;
    const onFailure = error => {
      if (!isCurrent() || (audio && this.serverAudio !== audio)) return;
      this.releaseAudio();
      onError?.(error);
    };
    try {
      if (this.cachedSpeech?.text !== text) {
        this.request = new AbortController();
        const timeout = setTimeout(() => {
          if (isCurrent()) this.request?.abort();
        }, QUESTION_AUDIO_REQUEST_TIMEOUT_MS);
        try {
          const blob = await voiceApi.synthesize(text, { questionId, interviewId, language: this.language, signal: this.request.signal });
          if (!isCurrent()) return;
          this.cachedSpeech = { text, blob };
        } finally {
          clearTimeout(timeout);
          if (isCurrent()) this.request = null;
        }
      }
      this.audioUrl = URL.createObjectURL(this.cachedSpeech.blob);
      audio = this.serverAudio = new Audio(this.audioUrl);
      audio.onplaying = () => { if (isCurrent()) onStart?.(); };
      audio.onended = () => {
        if (!isCurrent()) return;
        this.releaseAudio();
        onEnd?.();
      };
      audio.onerror = () => onFailure(new Error('Your browser could not play the question audio.'));
      this.startTimer = setTimeout(() => onFailure(new Error('Question audio did not start.')), SPEECH_START_TIMEOUT_MS);
      await audio.play();
    } catch (error) {
      onFailure(error);
    }
  }

  speak(text, callbacks = {}) {
    const canUseServer = typeof window.Audio === 'function';
    const play = (useServer, canFallback) => {
      this.stop();
      const playbackId = this.playbackId;
      const isCurrent = () => this.playbackId === playbackId;
      let started = false;
      const onError = error => {
        if (!isCurrent()) return;
        if (canFallback && !started) {
          this.preferServer = !useServer;
          play(!useServer, false);
        } else {
          this.stop();
          callbacks.onError?.(error);
        }
      };
      const onStart = () => {
        if (!isCurrent() || started) return;
        started = true;
        clearTimeout(this.startTimer);
        this.playbackTimer = setTimeout(
          () => onError(new Error('Question audio stopped responding.')),
          Math.min(45000, Math.max(8000, text.length * 100)),
        );
        callbacks.onStart?.();
      };
      const onEnd = () => {
        if (!isCurrent()) return;
        clearTimeout(this.startTimer);
        clearTimeout(this.playbackTimer);
        this.endTimer = setTimeout(() => { if (isCurrent()) callbacks.onEnd?.(); }, SPEECH_TAIL_DELAY_MS);
      };
      if (useServer) {
        this.serverSpeak(text, playbackId, { ...callbacks, onStart, onEnd, onError });
      } else {
        this.browserSpeak(text, { onStart, onEnd, onError });
      }
    };
    const useServer = canUseServer && (this.preferServer || !this.browserAvailable);
    play(useServer, useServer ? this.browserAvailable : canUseServer);
  }

  browserSpeak(text, { onStart, onEnd, onError }) {
    try {
      const utterance = new SpeechSynthesisUtterance(text);
      const voice = this.synthesis.getVoices().find(item => item.lang?.toLowerCase().startsWith(this.language));
      if (this.language === 'hi' && !voice) throw new Error('A Hindi voice is unavailable.');
      utterance.lang = voice?.lang || 'en-US';
      if (voice) utterance.voice = voice;
      utterance.rate = text.length > 180 ? 0.91 : 0.98;
      utterance.onstart = onStart;
      utterance.onend = onEnd;
      utterance.onerror = () => onError(new Error('Browser speech synthesis failed.'));
      this.startTimer = setTimeout(() => onError(new Error('Browser speech synthesis did not start.')), SPEECH_START_TIMEOUT_MS);
      this.synthesis.speak(utterance);
    } catch (error) {
      onError(error);
    }
  }

  releaseAudio() {
    if (this.serverAudio) {
      this.serverAudio.onplaying = this.serverAudio.onended = this.serverAudio.onerror = null;
      this.serverAudio.pause();
      this.serverAudio = null;
    }
    if (this.audioUrl) {
      URL.revokeObjectURL(this.audioUrl);
      this.audioUrl = null;
    }
  }

  stop() {
    this.playbackId += 1;
    clearTimeout(this.startTimer);
    clearTimeout(this.playbackTimer);
    clearTimeout(this.endTimer);
    this.request?.abort();
    this.request = null;
    this.synthesis?.cancel();
    this.releaseAudio();
  }
}

export class ListeningAcknowledgments {
  constructor(interviewId, language = 'en') {
    this.interviewId = interviewId;
    this.language = language;
    this.cues = language === 'hi' ? HINDI_ACKNOWLEDGMENTS : ACKNOWLEDGMENTS;
    this.clips = new Map();
    this.nextClip = 0;
  }

  noteSpeech() {
    if (this.played || !window.Audio) return;
    this.speechStartedAt ??= performance.now();
    if (!this.request) this.loadClips();
  }

  loadClips() {
    this.request = new AbortController();
    const { signal } = this.request;
    for (const cue of this.cues) {
      voiceApi.synthesize(cue.text, { interviewId: this.interviewId, language: this.language, signal }).then(blob => {
        if (signal.aborted) return;
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        audio.volume = 0.25;
        this.clips.set(cue, { audio, url });
      }).catch(() => {});
    }
  }

  acknowledge() {
    if (this.played || this.speechStartedAt == null || performance.now() - this.speechStartedAt < ACKNOWLEDGMENT_MIN_SPEECH_MS) return;
    const cue = this.cues[this.nextClip];
    const clip = this.clips.get(cue);
    if (!clip) return;
    this.played = true;
    this.activeAudio = clip.audio;
    clip.audio.currentTime = 0;
    this.timer = setTimeout(() => this.pause(), ACKNOWLEDGMENT_MAX_PLAYBACK_MS);
    clip.audio.play().then(() => {
      if (this.activeAudio !== clip.audio) return;
      this.nextClip = (this.nextClip + 1) % this.cues.length;
    }).catch(() => {});
  }

  pause() {
    clearTimeout(this.timer);
    this.activeAudio?.pause();
    this.activeAudio = null;
    this.speechStartedAt = null;
  }

  reset() {
    this.pause();
    this.played = false;
  }

  dispose() {
    this.pause();
    this.request?.abort();
    for (const { url } of this.clips.values()) URL.revokeObjectURL(url);
    this.clips.clear();
  }
}

class LiveTranscription {
  constructor(onTranscript, onUnavailable, language) {
    this.onTranscript = onTranscript;
    this.onUnavailable = onUnavailable;
    this.language = language;
    this.queuedAudio = [];
  }

  async prepare(context, source) {
    if (!context.audioWorklet || !window.AudioWorkletNode || !window.WebSocket || context.sampleRate < 16000) {
      this.stop(true);
      return;
    }
    try {
      await context.audioWorklet.addModule(new URL('./voice-processor.js?v=4', import.meta.url));
      if (this.closed) return;
      const node = this.node = new AudioWorkletNode(context, 'voice-processor', {
        channelCount: 1, channelCountMode: 'explicit',
      });
      node.onprocessorerror = () => this.stop(true);
      node.port.onmessage = ({ data }) => this.sendAudio(data);
      node.connect(context.destination);
      source.connect(node);
      if (this.paused) node.port.postMessage('pause');
    } catch {
      this.stop(true);
    }
  }

  async begin() {
    await this.ready;
    if (this.closed || !this.node) return;
    try {
      const socket = this.socket = voiceApi.openLiveTranscription(this.language);
      this.openTimer = setTimeout(() => this.stop(true), SPEECH_START_TIMEOUT_MS);
      socket.onopen = () => {
        clearTimeout(this.openTimer);
        for (const buffer of this.queuedAudio) socket.send(buffer);
        this.queuedAudio = [];
      };
      socket.onclose = () => this.stop(true);
      socket.onerror = () => this.stop(true);
      socket.onmessage = event => {
        if (this.closed) return;
        try {
          const { partial_text, text } = JSON.parse(event.data);
          const preview = partial_text ?? text;
          if (typeof preview === 'string') this.onTranscript(preview);
        } catch {
          this.stop(true);
        }
      };
    } catch {
      this.stop(true);
    }
  }

  sendAudio(data) {
    if (this.closed) return;
    const socket = this.socket;
    if (!socket) {
      // Keep 1.6 seconds of preview audio while the speech detector starts.
      this.queuedAudio.push(data);
      if (this.queuedAudio.length > LIVE_TRANSCRIPTION_PRE_ROLL_CHUNKS) this.queuedAudio.shift();
    } else if (socket.readyState === WebSocket.CONNECTING && this.queuedAudio.length < 25) {
      this.queuedAudio.push(data);
    } else if (socket.readyState === WebSocket.OPEN && socket.bufferedAmount < 128000) {
      socket.send(data);
    } else {
      this.stop(true);
    }
  }

  setPaused(paused) {
    this.paused = paused;
    this.node?.port.postMessage(paused ? 'pause' : 'resume');
  }

  stop(unavailable = false) {
    if (this.closed) return;
    this.closed = true;
    clearTimeout(this.openTimer);
    this.node?.port.close();
    this.node?.disconnect();
    this.queuedAudio = [];
    if (this.socket?.readyState < WebSocket.CLOSING) this.socket.close();
    if (unavailable) this.onUnavailable();
  }
}

export class RecordedSpeechProvider {
  constructor(language = 'en') {
    this.language = language;
  }

  get available() { return Boolean(window.MediaRecorder && (window.AudioContext || window.webkitAudioContext)); }
  get hasRecording() { return Boolean(this.recorder); }

  start(stream, { silenceMs, recordingLimitSeconds, livePreview, onSpeech, onSpeechActivity, onTranscript, onPreviewUnavailable,
    onSilence, onIdleLimit, onLimit, onInterrupted, onError }) {
    this.stop();
    const supportedMime = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4']
      .find(mime => MediaRecorder.isTypeSupported?.(mime));
    const recorder = new MediaRecorder(stream, {
      audioBitsPerSecond: 48000,
      ...(supportedMime ? { mimeType: supportedMime } : {}),
    });
    this.recorder = recorder;
    this.finishing = false;
    this.remainingMs = recordingLimitSeconds ? recordingLimitSeconds * 1000 - 2000 : MAX_RECORDING_MS;
    this.heardSpeech = false;
    this.lastSpeechAt = null;
    const parts = [];
    const started = performance.now();
    this.finished = new Promise(resolve => {
      let interrupted = false;
      recorder.ondataavailable = event => { if (event.data.size) parts.push(event.data); };
      recorder.onerror = () => { interrupted = true; };
      recorder.onstop = () => {
        const mimeType = parts.find(part => part.type)?.type || recorder.mimeType;
        const recording = new Blob(parts, { type: mimeType });
        console.debug('[voice_recording]', {
          event: 'stop', format: mimeType, audio_bytes: recording.size,
          elapsed_ms: Math.round(performance.now() - started), interrupted,
        });
        resolve({ recording, interrupted, durationMs: performance.now() - started });
        if (this.recorder === recorder && !this.finishing) {
          this.stopMonitoring();
          onInterrupted();
        }
      };
    });
    // Start at the beginning of the answer window so the final upload includes the initial words.
    recorder.start(1000);
    console.debug('[voice_recording]', { event: 'start', format: recorder.mimeType });
    this.onLimit = () => (this.heardSpeech ? onLimit : onIdleLimit)();
    this.armLimit();

    const AudioContext = window.AudioContext || window.webkitAudioContext;
    const context = this.audioContext = new AudioContext();
    const analyser = context.createAnalyser();
    analyser.fftSize = 2048;
    this.audioSource = context.createMediaStreamSource(stream);
    this.audioSource.connect(analyser);
    if (livePreview) {
      this.liveTranscription = new LiveTranscription(onTranscript, onPreviewUnavailable, this.language);
      this.liveTranscription.ready = this.liveTranscription.prepare(context, this.audioSource);
    }
    const samples = new Float32Array(analyser.fftSize);
    let activeFrames = 0;
    let noiseFloor = 0.003;
    let referenceLevel = 0;
    let levelChangedAt = performance.now();
    let envelopeChanges = 0;
    let firstSpeechAt = 0;
    let pauseAllowance = silenceMs;
    this.activityTimer = setInterval(() => {
      if (recorder.state !== 'recording' || context.state !== 'running') return;
      analyser.getFloatTimeDomainData(samples);
      let squareSum = 0;
      for (const sample of samples) squareSum += sample * sample;
      const rms = Math.sqrt(squareSum / samples.length);
      const now = performance.now();
      const threshold = Math.max(0.006, noiseFloor * 1.8);
      if (Math.abs(rms - referenceLevel) >= Math.max(0.0015, referenceLevel * 0.18)) {
        if (rms >= threshold && referenceLevel >= threshold) envelopeChanges += 1;
        referenceLevel = rms;
        levelChangedAt = now;
      }
      // A steady fan may stay above the threshold through the entire turn.
      const steadySound = now - levelChangedAt >= STEADY_SOUND_MS;
      if (rms >= threshold && !steadySound) {
        activeFrames += 1;
        if (this.heardSpeech || (activeFrames >= MIN_SPEECH_FRAMES && envelopeChanges >= 2)) {
          // A candidate who resumed after a long pause gets more time for later pauses.
          const gap = now - this.lastSpeechAt;
          if (this.heardSpeech && gap >= pauseAllowance * 0.65) {
            pauseAllowance = Math.min(2800, Math.max(pauseAllowance, gap + 700));
          }
          this.lastSpeechAt = now;
          if (!this.heardSpeech) {
            this.heardSpeech = true;
            firstSpeechAt = now;
            this.liveTranscription?.begin();
            onSpeech();
          }
          onSpeechActivity?.();
        }
      } else {
        activeFrames = Math.max(0, activeFrames - 1);
        envelopeChanges = 0;
        noiseFloor = 0.9 * noiseFloor + 0.1 * rms;
      }
      const endOfTurnPauseMs = this.lastSpeechAt - firstSpeechAt >= 4000
        ? Math.max(pauseAllowance, silenceMs + 650) : pauseAllowance;
      if (this.heardSpeech && now - this.lastSpeechAt >= endOfTurnPauseMs) onSilence();
    }, SPEECH_SAMPLE_MS);
    this.contextTimer = setTimeout(() => {
      if (context.state !== 'running') onError();
    }, SPEECH_START_TIMEOUT_MS);
    context.resume().catch(() => {
      if (this.recorder === recorder) onError();
    });
  }

  armLimit() {
    this.recordingStartedAt = performance.now();
    this.limitTimer = setTimeout(this.onLimit, this.remainingMs);
  }

  stopMonitoring() {
    clearTimeout(this.limitTimer);
    clearTimeout(this.contextTimer);
    clearInterval(this.activityTimer);
    this.liveTranscription?.stop();
    this.liveTranscription = null;
    this.audioSource?.disconnect();
    this.audioSource = null;
    this.audioContext?.close().catch(() => {});
    this.audioContext = null;
  }

  pause() {
    if (this.recorder?.state !== 'recording') return;
    clearTimeout(this.limitTimer);
    this.remainingMs -= performance.now() - this.recordingStartedAt;
    this.recorder.pause();
    this.liveTranscription?.setPaused(true);
  }

  resume() {
    if (this.recorder?.state !== 'paused') return;
    this.lastSpeechAt = performance.now();
    this.recorder.resume();
    this.liveTranscription?.setPaused(false);
    this.armLimit();
  }

  async finish() {
    const recorder = this.recorder;
    if (!recorder) return null;
    this.finishing = true;
    clearInterval(this.activityTimer);
    clearTimeout(this.limitTimer);
    clearTimeout(this.contextTimer);
    this.liveTranscription?.stop();
    if (recorder.state !== 'inactive') recorder.stop();
    let deadline;
    const capture = await Promise.race([
      this.finished,
      new Promise(resolve => { deadline = setTimeout(() => resolve(null), RECORDING_FINALIZE_TIMEOUT_MS); }),
    ]).finally(() => clearTimeout(deadline));
    if (this.recorder !== recorder) return null;
    this.recorder = null;
    this.stopMonitoring();
    return capture;
  }

  stop() {
    this.stopMonitoring();
    const recorder = this.recorder;
    this.recorder = null;
    this.finished = null;
    if (recorder && recorder.state !== 'inactive') recorder.stop();
  }
}

export class BrowserSpeechToTextProvider {
  constructor(language = 'en') {
    this.language = language;
    this.Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    this.recognition = null;
  }

  get available() { return Boolean(this.Recognition); }

  start({ onTranscript, onStop } = {}) {
    if (!this.available) return;
    this.stop();
    let recognition;
    try {
      recognition = new this.Recognition();
    } catch {
      onStop?.();
      return;
    }
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = this.language === 'hi' ? 'hi-IN' : 'en-IN';
    recognition.onresult = event => {
      clearTimeout(this.startTimer);
      // SpeechRecognition returns the complete current result list, including final segments.
      const snapshot = Array.from(event.results, result => result[0].transcript.trim()).join(' ').trim();
      if (snapshot && !window.speechSynthesis?.speaking) onTranscript(snapshot);
    };
    const finish = () => {
      this.stop();
      onStop?.();
    };
    recognition.onend = finish;
    recognition.onerror = finish;
    this.recognition = recognition;
    recognition.onstart = () => clearTimeout(this.startTimer);
    this.startTimer = setTimeout(finish, SPEECH_START_TIMEOUT_MS);
    try {
      recognition.start();
    } catch {
      finish();
    }
  }

  stop() {
    clearTimeout(this.startTimer);
    if (!this.recognition) return;
    this.recognition.onresult = null;
    this.recognition.onstart = null;
    this.recognition.onend = null;
    this.recognition.onerror = null;
    try {
      if (this.recognition.abort) this.recognition.abort();
      else this.recognition.stop();
    } catch { /* already stopped */ }
    this.recognition = null;
  }
}

export async function requestInterviewMedia() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera and microphone access are not supported in this browser.');
  return navigator.mediaDevices.getUserMedia({ video: true, audio: true });
}

export async function requestInterviewCamera() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera access is not supported in this browser.');
  return navigator.mediaDevices.getUserMedia({ video: true, audio: false });
}

export async function requestInterviewMicrophone() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('Microphone access is not supported in this browser.');
  return navigator.mediaDevices.getUserMedia({
    video: false,
    audio: { channelCount: { ideal: 1 }, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
}

export function stopInterviewMedia(stream) {
  stream?.getTracks().forEach(track => track.stop());
}
