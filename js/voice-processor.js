const SAMPLE_RATE = 16000;

class VoiceProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Int16Array(SAMPLE_RATE / 10);
    this.length = 0;
    this.phase = 0;
    this.sum = 0;
    this.count = 0;
    this.port.onmessage = () => {
      this.flush();
      this.port.postMessage(null);
      this.finished = true;
    };
  }

  flush() {
    if (!this.length) return;
    const buffer = this.samples.slice(0, this.length).buffer;
    this.port.postMessage(buffer, [buffer]);
    this.length = 0;
  }

  process(inputs) {
    if (this.finished) return false;
    for (const value of inputs[0][0] || []) {
      this.sum += value;
      this.count += 1;
      this.phase += SAMPLE_RATE;
      if (this.phase < sampleRate) continue;
      this.phase -= sampleRate;
      this.samples[this.length++] = Math.max(-32768, Math.min(32767, 32768 * this.sum / this.count));
      this.sum = 0;
      this.count = 0;
      if (this.length === this.samples.length) this.flush();
    }
    return true;
  }
}

registerProcessor('voice-processor', VoiceProcessor);
