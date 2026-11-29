// Collects microphone samples in blocks; automatic mode also reports each block's RMS level.
class VipAudioCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.blockSize = 2048;
    this.samples = new Float32Array(this.blockSize);
    this.offset = 0;
    this.squareSum = 0;
    this.muted = true;
    this.vadEnabled = false;
    this.port.onmessage = ({ data }) => {
      if (data.type === "set_muted") {
        if (data.muted !== this.muted) { // repeated messages must not drop the current block
          this.muted = data.muted;
          this.samples = new Float32Array(this.blockSize);
          this.offset = 0;
          this.squareSum = 0;
        }
      } else if (data.type === "set_vad_enabled") {
        this.vadEnabled = data.enabled;
      } else if (data.type === "flush") {
        if (this.offset > 0) {
          this.port.postMessage({ type: "audio", samples: this.samples.slice(0, this.offset) });
        }
        this.samples = new Float32Array(this.blockSize);
        this.offset = 0;
        this.squareSum = 0;
        this.port.postMessage({ type: "flushed" });
      }
    };
  }

  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    if (input && !this.muted) {
      for (const sample of input) {
        this.samples[this.offset] = sample;
        this.squareSum += sample * sample;
        this.offset += 1;
        if (this.offset === this.blockSize) {
          if (this.vadEnabled) {
            this.port.postMessage({
              type: "level",
              rms: Math.sqrt(this.squareSum / this.blockSize),
              durationMs: (this.blockSize / sampleRate) * 1000,
            });
          }
          this.port.postMessage({ type: "audio", samples: this.samples });
          this.samples = new Float32Array(this.blockSize);
          this.offset = 0;
          this.squareSum = 0;
        }
      }
    }

    for (const channel of outputs[0] ?? []) {
      channel.fill(0);
    }
    return true;
  }
}

registerProcessor("vip-audio-capture", VipAudioCaptureProcessor);
