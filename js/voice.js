const SPEECH_TAIL_DELAY_MS = 500;

export class BrowserTextToSpeechProvider {
  constructor() {
    this.synthesis = window.speechSynthesis;
    this.endTimer = null;
    this.playbackId = 0;
    this.serverAudio = null;
  }

  get available() {
    return Boolean((this.synthesis && window.SpeechSynthesisUtterance) || window.location?.protocol === 'https:' || ['localhost', '127.0.0.1'].includes(window.location?.hostname));
  }

  async serverSpeak(text, callbacks) {
    const playbackId = this.playbackId;
    const token = localStorage.getItem('interviewai_access_token');
    const apiBase = window.INTERVIEW_API_BASE
      ? String(window.INTERVIEW_API_BASE).replace(/\/+$/, '')
      : (window.location.protocol === 'http:' || window.location.protocol === 'https:' ? '/api' : '');
    const response = await fetch(`${apiBase}/voice/synthesize?text=${encodeURIComponent(text)}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!response.ok) throw new Error('Server voice could not be generated.');
    const blob = await response.blob();
    if (this.playbackId !== playbackId) return false;
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    this.serverAudio = audio;
    audio.onplay = () => callbacks.onStart?.();
    audio.onended = () => {
      URL.revokeObjectURL(url);
      this.serverAudio = null;
      if (this.playbackId === playbackId) callbacks.onEnd?.();
    };
    audio.onerror = () => {
      URL.revokeObjectURL(url);
      this.serverAudio = null;
      if (this.playbackId === playbackId) callbacks.onError?.(new Error('Audio playback failed.'));
    };
    await audio.play();
    return true;
  }

  async waitForVoices() {
    if (!this.available) return;
    const voices = this.synthesis.getVoices();
    if (voices.length) return;
    await new Promise(resolve => {
      const finish = () => {
        clearTimeout(timeout);
        this.synthesis.removeEventListener('voiceschanged', finish);
        resolve();
      };
      const timeout = setTimeout(finish, 800);
      this.synthesis.addEventListener('voiceschanged', finish, { once: true });
    });
  }

  async speak(text, { onStart, onEnd, onError } = {}) {
    this.stop();
    const playbackId = this.playbackId;
    if (!this.synthesis || !window.SpeechSynthesisUtterance) {
      try {
        return await this.serverSpeak(text, { onStart, onEnd, onError });
      } catch (error) {
        onError?.(error);
        return false;
      }
    }
    await this.waitForVoices();
    if (this.playbackId !== playbackId) return false;
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = 'en-US';
    const normalizedLength = String(text || '').trim().length;
    utterance.rate = normalizedLength > 180 ? 0.91 : 0.98;
    utterance.pitch = 1;
    const voices = this.synthesis.getVoices();
    const preferredVoice = voices.find(voice => voice.lang && voice.lang.toLowerCase().startsWith('en')) || voices[0];
    if (preferredVoice) {
      utterance.voice = preferredVoice;
      utterance.lang = preferredVoice.lang || 'en-US';
    }
    utterance.onstart = () => { if (this.playbackId === playbackId) onStart?.(); };
    utterance.onend = () => {
      if (this.playbackId !== playbackId) return;
      this.endTimer = setTimeout(() => {
        this.endTimer = null;
        if (this.playbackId === playbackId) onEnd?.();
      }, SPEECH_TAIL_DELAY_MS);
    };
    utterance.onerror = event => {
      if (this.playbackId !== playbackId) return;
      this.serverSpeak(text, { onStart, onEnd, onError }).catch(error =>
        onError?.(new Error(`Text-to-speech failed and server fallback is unavailable: ${error.message}`))
      );
    };
    this.synthesis.speak(utterance);
    return true;
  }

  stop() {
    this.playbackId += 1;
    if (this.endTimer) {
      clearTimeout(this.endTimer);
      this.endTimer = null;
    }
    this.synthesis?.cancel();
    if (this.serverAudio) {
      this.serverAudio.pause();
      this.serverAudio = null;
    }
  }
}

export class BrowserSpeechToTextProvider {
  constructor() {
    this.Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    this.recognition = null;
    this.onInterim = null;
    this.onFinal = null;
    this.onStart = null;
    this.onEnd = null;
    this.onError = null;
  }

  get available() { return Boolean(this.Recognition); }

  start({ onInterim, onFinal, onStart, onEnd, onError } = {}) {
    if (!this.available) {
      onError?.(new Error('Voice input is not supported in this browser'));
      return false;
    }
    this.stop();
    this.onInterim = onInterim;
    this.onFinal = onFinal;
    this.onStart = onStart;
    this.onEnd = onEnd;
    this.onError = onError;
    const recognition = new this.Recognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = 'en-US';
    recognition.onresult = event => {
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
      if (interim) this.onInterim?.(interim.trim());
      if (finalText) this.onFinal?.(finalText.trim());
    };
    recognition.onend = () => this.onEnd?.();
    recognition.onerror = event => {
      const message = event.error === 'not-allowed' || event.error === 'service-not-allowed'
        ? 'Microphone access is required for the voice interview.'
        : (event.error || 'Speech recognition failed.');
      this.onError?.(new Error(message));
    };
    this.recognition = recognition;
    recognition.onstart = () => this.onStart?.();
    try {
      recognition.start();
    } catch (error) {
      this.recognition = null;
      this.onError?.(error);
      return false;
    }
    return true;
  }

  stop() {
    if (!this.recognition) return;
    this.recognition.onresult = null;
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
