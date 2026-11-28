// Collects microphone samples in blocks and posts them to the page while unmuted.
// The page decides when a turn starts and ends (push-to-talk); on "flush" the partial last
// block is posted too, followed by "flushed", so no words at the end of a turn are lost.
class VipAudioCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.blockSize = 2048;
    this.samples = new Float32Array(this.blockSize);
    this.offset = 0;
    this.muted = true;
    this.port.onmessage = ({ data }) => {
      if (data.type === "set_muted") {
        if (data.muted !== this.muted) { // repeated messages must not drop the current block
          this.muted = data.muted;
          this.samples = new Float32Array(this.blockSize);
          this.offset = 0;
        }
      } else if (data.type === "flush") {
        if (this.offset > 0) {
          this.port.postMessage({ type: "audio", samples: this.samples.slice(0, this.offset) });
        }
        this.samples = new Float32Array(this.blockSize);
        this.offset = 0;
        this.port.postMessage({ type: "flushed" });
      }
    };
  }

  process(inputs, outputs) {
    const input = inputs[0]?.[0];
    if (input && !this.muted) {
      for (const sample of input) {
        this.samples[this.offset] = sample;
        this.offset += 1;
        if (this.offset === this.blockSize) {
          this.port.postMessage({ type: "audio", samples: this.samples });
          this.samples = new Float32Array(this.blockSize);
          this.offset = 0;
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
