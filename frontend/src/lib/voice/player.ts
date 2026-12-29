import { float32LeToFloat32, parseWav, pcm16ToFloat32 } from "./audio";

type Ctx = AudioContext;
const AC: (typeof AudioContext) | undefined = typeof window !== "undefined"
  ? (window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext)
  : undefined;

/** One shared AudioContext, created/resumed inside a user gesture (required on iOS Safari). */
let shared: Ctx | null = null;
export function audioContext(): Ctx | null {
  if (!AC) return null;
  if (!shared || shared.state === "closed") shared = new AC();
  if (shared.state === "suspended") void shared.resume();
  return shared;
}

interface Pcm { sampleRate: number; channels: number; bits: number; format: number }

/**
 * TTS playback queue. Binary frames belong to the utterance of the last tts.start. WAV frames are parsed and
 * scheduled at once (gapless); headerless frames continue the last WAV format (or raw linear16); compressed formats
 * are decoded per frame when possible, else at tts.end. stopAll() silences everything immediately (barge-in) and
 * drops further frames until the next tts.start.
 */
export class TtsPlayer {
  private ctx: Ctx;
  private out: GainNode;
  private analyser: AnalyserNode;
  private sources = new Set<AudioBufferSourceNode>();
  private next = 0;
  private current: { id: string; format: string; rate: number | null; pcm: Pcm | null; pending: Uint8Array[] } | null = null;
  onIdle: (() => void) | null = null;

  constructor(ctx: Ctx) {
    this.ctx = ctx;
    this.out = ctx.createGain();
    this.analyser = ctx.createAnalyser();
    this.analyser.fftSize = 512;
    this.out.connect(this.analyser);
    this.analyser.connect(ctx.destination);
  }

  get playing(): boolean {
    return this.sources.size > 0;
  }

  begin(id: string, format: string | null, sampleRate: number | null) {
    this.current = { id, format: (format ?? "wav").toLowerCase(), rate: sampleRate, pcm: null, pending: [] };
    this.out.gain.cancelScheduledValues(this.ctx.currentTime);
    this.out.gain.setValueAtTime(1, this.ctx.currentTime);
  }

  push(data: ArrayBuffer) {
    const c = this.current;
    if (!c) return;                                       // no tts.start, or dropped after barge-in
    const b = new Uint8Array(data);
    const wav = parseWav(b);
    if (wav) {
      c.pcm = { sampleRate: wav.sampleRate, channels: wav.channels, bits: wav.bits, format: wav.format };
      this.schedulePcm(b, wav.dataOffset, wav.dataLength, c.pcm);
      return;
    }
    if (c.pcm) { this.schedulePcm(b, 0, b.length, c.pcm); return; }
    if (c.format === "linear16" || c.format === "pcm" || c.format === "pcm_s16le") {
      c.pcm = { sampleRate: c.rate ?? 22050, channels: 1, bits: 16, format: 1 };
      this.schedulePcm(b, 0, b.length, c.pcm);
      return;
    }
    const copy = b.slice().buffer;                        // compressed (mp3/opus/aac…): try this frame alone
    this.ctx.decodeAudioData(copy).then((ab) => { if (this.current === c) this.schedule(ab); })
      .catch(() => { if (this.current === c) c.pending.push(b.slice()); });
  }

  /** tts.end: decode any compressed remainder. */
  end(id: string | null) {
    const c = this.current;
    if (!c || (id && c.id !== id)) return;
    if (c.pending.length) {
      const total = c.pending.reduce((n, p) => n + p.length, 0);
      const all = new Uint8Array(total);
      let o = 0;
      for (const p of c.pending) { all.set(p, o); o += p.length; }
      c.pending = [];
      this.ctx.decodeAudioData(all.buffer).then((ab) => { if (this.current === c) this.schedule(ab); }).catch(() => undefined);
    }
  }

  /** Barge-in: stop now (≤ one render quantum), clear the queue, ignore late frames. */
  stopAll() {
    this.current = null;
    const t = this.ctx.currentTime;
    this.out.gain.cancelScheduledValues(t);
    this.out.gain.setValueAtTime(0, t);
    for (const s of this.sources) { try { s.stop(); } catch { /* already stopped */ } }
    this.sources.clear();
    this.next = 0;
  }

  /** 0..1 output level for the mascot (real TTS amplitude). */
  level(): number {
    if (!this.sources.size) return 0;
    const buf = new Uint8Array(this.analyser.fftSize);
    this.analyser.getByteTimeDomainData(buf);
    let s = 0;
    for (let i = 0; i < buf.length; i++) { const v = (buf[i] - 128) / 128; s += v * v; }
    return Math.min(1, Math.sqrt(s / buf.length) * 4);
  }

  private schedulePcm(b: Uint8Array, offset: number, length: number, f: Pcm) {
    if (length <= 0) return;
    const samples = f.format === 3 && f.bits === 32 ? float32LeToFloat32(b, offset, length, f.channels)
      : f.bits === 16 ? pcm16ToFloat32(b, offset, length, f.channels) : null;
    if (!samples || !samples.length) return;
    const ab = this.ctx.createBuffer(1, samples.length, f.sampleRate);
    ab.getChannelData(0).set(samples);
    this.schedule(ab);
  }

  private schedule(ab: AudioBuffer) {
    const src = this.ctx.createBufferSource();
    src.buffer = ab;
    src.connect(this.out);
    const at = Math.max(this.ctx.currentTime + 0.02, this.next);
    src.start(at);
    this.next = at + ab.duration;
    this.sources.add(src);
    src.onended = () => {
      this.sources.delete(src);
      if (!this.sources.size) this.onIdle?.();
    };
  }
}
