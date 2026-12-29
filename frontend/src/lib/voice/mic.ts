import { Downsampler, rms16 } from "./audio";

const WORKLET = `
class BitemeMic extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(2048); this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) {
      for (let i = 0; i < ch.length; i++) {
        this.buf[this.n++] = ch[i];
        if (this.n === this.buf.length) { this.port.postMessage(this.buf.slice(0)); this.n = 0; }
      }
    }
    return true;
  }
}
registerProcessor("biteme-mic", BitemeMic);`;

export type MicFrame = (pcm16k: Int16Array, rms: number, frameMs: number) => void;

/**
 * Mic → 16 kHz mono PCM s16le frames (~43 ms). AudioWorklet where available (Chrome, Safari ≥ 14.5),
 * ScriptProcessor fallback. Echo cancellation / noise suppression requested so barge-in isn't triggered by our TTS.
 */
export class MicCapture {
  private stream: MediaStream | null = null;
  private node: AudioNode | null = null;
  private src: MediaStreamAudioSourceNode | null = null;
  private mute: GainNode | null = null;
  private onFrame: MicFrame;
  constructor(onFrame: MicFrame) {
    this.onFrame = onFrame;
  }

  get active() { return this.stream !== null; }

  async start(ctx: AudioContext): Promise<void> {
    if (this.stream) return;
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser can't use the microphone here.");
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const ds = new Downsampler(ctx.sampleRate, 16000);
    const handle = (x: Float32Array) => {
      const pcm = ds.process(x);
      this.onFrame(pcm, rms16(pcm), (x.length / ctx.sampleRate) * 1000);
    };
    this.src = ctx.createMediaStreamSource(this.stream);
    this.mute = ctx.createGain();
    this.mute.gain.value = 0;                              // keep the graph pulling without echoing the mic
    let node: AudioNode | null = null;
    if (ctx.audioWorklet && typeof AudioWorkletNode !== "undefined") {
      try {
        const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
        await ctx.audioWorklet.addModule(url);
        URL.revokeObjectURL(url);
        const w = new AudioWorkletNode(ctx, "biteme-mic");
        w.port.onmessage = (e: MessageEvent<Float32Array>) => handle(e.data);
        node = w;
      } catch {
        node = null;
      }
    }
    if (!node) {
      const sp = ctx.createScriptProcessor(2048, 1, 1);
      sp.onaudioprocess = (e: AudioProcessingEvent) => handle(new Float32Array(e.inputBuffer.getChannelData(0)));
      node = sp;
    }
    this.src.connect(node);
    node.connect(this.mute);
    this.mute.connect(ctx.destination);
    this.node = node;
  }

  stop() {
    this.stream?.getTracks().forEach((t) => t.stop());
    try { this.src?.disconnect(); this.node?.disconnect(); this.mute?.disconnect(); } catch { /* already gone */ }
    if (this.node instanceof AudioWorkletNode) this.node.port.onmessage = null;
    this.stream = null; this.node = null; this.src = null; this.mute = null;
  }
}
