import { voiceApi } from './api.js?v=workspace-7';

const SPEECH_TAIL_DELAY_MS = 500;
const SPEECH_START_TIMEOUT_MS = 2500;
const MAX_RECORDING_MS = 120000;

export class BrowserTextToSpeechProvider {
  constructor() {
    this.synthesis = window.speechSynthesis;
    this.preferServer = !this.synthesis || !window.SpeechSynthesisUtterance;
    this.playbackId = 0;
  }

  get available() {
    return !this.preferServer || typeof window.Audio === 'function';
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
          if (isCurrent()) this.request.abort();
        }, 20000);
        try {
          const blob = await voiceApi.synthesize(text, { questionId, interviewId, signal: this.request.signal });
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
        this.endTimer = setTimeout(() => onEnd?.(), SPEECH_TAIL_DELAY_MS);
      };
      audio.onerror = () => onFailure(new Error('Your browser could not play the question audio.'));
      await audio.play();
    } catch (error) {
      onFailure(error);
    }
  }

  speak(text, callbacks = {}) {
    this.stop();
    const playbackId = this.playbackId;
    if (this.preferServer) return this.serverSpeak(text, playbackId, callbacks);

    const isCurrent = () => this.playbackId === playbackId && !this.preferServer;
    const fallback = () => {
      if (!isCurrent()) return;
      this.preferServer = true;
      clearTimeout(this.startTimer);
      this.synthesis.cancel();
      this.serverSpeak(text, playbackId, callbacks);
    };
    try {
      const utterance = new SpeechSynthesisUtterance(text);
      const voice = this.synthesis.getVoices().find(item => item.lang?.toLowerCase().startsWith('en'));
      utterance.lang = voice?.lang || 'en-US';
      if (voice) utterance.voice = voice;
      utterance.rate = text.length > 180 ? 0.91 : 0.98;
      utterance.onstart = () => {
        if (!isCurrent()) return;
        clearTimeout(this.startTimer);
        callbacks.onStart?.();
      };
      utterance.onend = () => {
        if (!isCurrent()) return;
        clearTimeout(this.startTimer);
        this.endTimer = setTimeout(() => callbacks.onEnd?.(), SPEECH_TAIL_DELAY_MS);
      };
      utterance.onerror = fallback;
      this.startTimer = setTimeout(fallback, SPEECH_START_TIMEOUT_MS);
      this.synthesis.speak(utterance);
    } catch {
      fallback();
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
    clearTimeout(this.endTimer);
    this.request?.abort();
    this.request = null;
    this.synthesis?.cancel();
    this.releaseAudio();
  }
}

export class RecordedSpeechProvider {
  get available() { return typeof window.MediaRecorder === 'function'; }
  get hasRecording() { return Boolean(this.recorder); }

  start(stream, { onLimit, onError }) {
    this.stop();
    const supportedMime = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4']
      .find(mime => MediaRecorder.isTypeSupported?.(mime));
    const recorder = new MediaRecorder(stream, {
      audioBitsPerSecond: 48000,
      ...(supportedMime ? { mimeType: supportedMime } : {}),
    });
    this.recorder = recorder;
    const parts = [];
    this.finished = new Promise(resolve => {
      let failed = false;
      recorder.ondataavailable = event => { if (event.data.size) parts.push(event.data); };
      recorder.onstop = () => {
        if (this.recorder === recorder) clearTimeout(this.limitTimer);
        const mimeType = parts.find(part => part.type)?.type || recorder.mimeType;
        resolve(failed ? null : new Blob(parts, { type: mimeType }));
      };
      recorder.onerror = () => {
        failed = true;
        resolve(null);
        if (this.recorder === recorder) onError();
      };
    });
    recorder.start();
    this.limitTimer = setTimeout(() => {
      if (recorder.state !== 'inactive') recorder.stop();
      onLimit();
    }, MAX_RECORDING_MS);
  }

  pause() {
    if (this.recorder?.state === 'recording') this.recorder.pause();
  }

  resume() {
    if (this.recorder?.state === 'paused') this.recorder.resume();
  }

  async finish() {
    const recorder = this.recorder;
    if (!recorder) return null;
    clearTimeout(this.limitTimer);
    if (recorder.state !== 'inactive') recorder.stop();
    const audio = await this.finished;
    if (this.recorder === recorder) this.recorder = null;
    return audio;
  }

  stop() {
    clearTimeout(this.limitTimer);
    const recorder = this.recorder;
    this.recorder = null;
    this.finished = null;
    if (recorder && recorder.state !== 'inactive') recorder.stop();
  }
}

export class BrowserSpeechToTextProvider {
  constructor() {
    this.Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    this.recognition = null;
  }

  get available() { return Boolean(this.Recognition); }

  start({ onInterim, onFinal, onStart, onEnd, onError } = {}) {
    if (!this.available) {
      onError?.(new Error('Voice input is not supported in this browser'));
      return false;
    }
    this.stop();
    let recognition;
    try {
      recognition = new this.Recognition();
    } catch (error) {
      onError?.(error);
      return false;
    }
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = 'en-US';
    recognition.onresult = event => {
      clearTimeout(this.startTimer);
      let interim = '';
      let finalText = '';
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const transcript = event.results[index][0].transcript.trim();
        if (event.results[index].isFinal) finalText += `${transcript} `;
        else interim += `${transcript} `;
      }
      if (window.speechSynthesis?.speaking) {
        console.debug('[voice] discarded STT result while TTS is speaking');
        return;
      }
      if (interim) onInterim?.(interim.trim());
      if (finalText) onFinal?.(finalText.trim());
    };
    recognition.onend = () => {
      clearTimeout(this.startTimer);
      onEnd?.();
    };
    recognition.onerror = event => {
      clearTimeout(this.startTimer);
      onError?.(new Error(event.error || 'Speech recognition failed.'));
    };
    this.recognition = recognition;
    recognition.onstart = () => {
      clearTimeout(this.startTimer);
      onStart?.();
    };
    this.startTimer = setTimeout(() => {
      this.stop();
      onError?.(new Error('Browser speech recognition did not start.'));
    }, SPEECH_START_TIMEOUT_MS);
    try {
      recognition.start();
    } catch (error) {
      this.stop();
      onError?.(error);
      return false;
    }
    return true;
  }

  stop() {
    clearTimeout(this.startTimer);
    if (!this.recognition) return;
    this.recognition.onresult = null;
    this.recognition.onstart = null;
    this.recognition.onend = null;
    this.recognition.onerror = null;
    try { this.recognition.stop(); } catch (error) { /* already stopped */ }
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
  return navigator.mediaDevices.getUserMedia({ video: false, audio: true });
}

export function stopInterviewMedia(stream) {
  stream?.getTracks().forEach(track => track.stop());
}
