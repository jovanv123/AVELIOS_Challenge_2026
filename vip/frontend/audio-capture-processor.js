class VipAudioCaptureProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.blockSize = 2048;
    this.samples = new Float32Array(this.blockSize);
    this.offset = 0;
    this.muted = false;
    this.speechActive = false;
    this.loudBlocks = 0;
    this.quietSamples = 0;
    const silenceMs = options?.processorOptions?.silenceMs ?? 450;
    this.silenceLimit = Math.round((sampleRate * silenceMs) / 1000);
    this.port.onmessage = ({ data }) => {
      if (data.type === "set_muted") {
        this.muted = data.muted;
        this.speechActive = false;
        this.loudBlocks = 0;
        this.quietSamples = 0;
        this.samples.fill(0);
        this.offset = 0;
      }
    };
  }

  flushBlock() {
    const samples = this.samples;
    this.port.postMessage({ type: "audio", samples });

    let energy = 0;
    for (const sample of samples) {
      energy += sample * sample;
    }
    const loud = Math.sqrt(energy / samples.length) > 0.012;

    if (loud) {
      this.loudBlocks += 1;
      this.quietSamples = 0;
      if (!this.speechActive && this.loudBlocks >= 2) {
        this.speechActive = true;
        this.port.postMessage({ type: "speech_started" });
      }
    } else {
      this.loudBlocks = 0;
      if (this.speechActive) {
        this.quietSamples += samples.length;
        if (this.quietSamples >= this.silenceLimit) {
          this.speechActive = false;
          this.quietSamples = 0;
          this.port.postMessage({ type: "speech_stopped" });
        }
      }
    }

    this.samples = new Float32Array(this.blockSize);
    this.offset = 0;
  }

  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    if (input && !this.muted) {
      for (const sample of input) {
        this.samples[this.offset] = sample;
        this.offset += 1;
        if (this.offset === this.blockSize) {
          this.flushBlock();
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
