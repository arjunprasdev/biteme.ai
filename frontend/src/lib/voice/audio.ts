/** Pure audio helpers (WAV parsing, PCM conversion, resampling, VAD). No Web Audio objects here. */

export interface WavInfo { sampleRate: number; channels: number; bits: number; format: number; dataOffset: number; dataLength: number }

const ascii = (b: Uint8Array, o: number) => String.fromCharCode(b[o], b[o + 1], b[o + 2], b[o + 3]);

/** Parses a RIFF/WAVE header (PCM 16-bit or float 32). Streaming headers with a 0/oversized data size use the rest. */
export function parseWav(b: Uint8Array): WavInfo | null {
  if (b.length < 12 || ascii(b, 0) !== "RIFF" || ascii(b, 8) !== "WAVE") return null;
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let o = 12;
  let fmt: Omit<WavInfo, "dataOffset" | "dataLength"> | null = null;
  while (o + 8 <= b.length) {
    const id = ascii(b, o);
    const size = v.getUint32(o + 4, true);
    if (id === "fmt " && o + 24 <= b.length) {
      fmt = { format: v.getUint16(o + 8, true), channels: v.getUint16(o + 10, true), sampleRate: v.getUint32(o + 12, true), bits: v.getUint16(o + 22, true) };
    } else if (id === "data") {
      if (!fmt) return null;
      const start = o + 8;
      const len = size === 0 || size === 0xffffffff || start + size > b.length ? b.length - start : size;
      return { ...fmt, dataOffset: start, dataLength: len - (len % ((fmt.bits / 8) * fmt.channels || 1)) };
    }
    o += 8 + size + (size % 2);
  }
  return null;
}

/** Interleaved PCM16 LE → per-channel Float32 (first channel only; TTS is mono). */
export function pcm16ToFloat32(b: Uint8Array, offset = 0, length = b.length - offset, channels = 1): Float32Array {
  const frames = Math.floor(length / 2 / Math.max(1, channels));
  const out = new Float32Array(frames);
  const v = new DataView(b.buffer, b.byteOffset + offset, frames * 2 * Math.max(1, channels));
  for (let i = 0; i < frames; i++) out[i] = v.getInt16(i * 2 * channels, true) / 32768;
  return out;
}

export function float32LeToFloat32(b: Uint8Array, offset: number, length: number, channels = 1): Float32Array {
  const frames = Math.floor(length / 4 / Math.max(1, channels));
  const out = new Float32Array(frames);
  const v = new DataView(b.buffer, b.byteOffset + offset, frames * 4 * Math.max(1, channels));
  for (let i = 0; i < frames; i++) out[i] = v.getFloat32(i * 4 * channels, true);
  return out;
}

/**
 * Streaming linear downsampler Float32 @inRate → Int16 @outRate (16 kHz). Keeps fractional position across calls,
 * so consecutive mic blocks join without clicks. Upsampling is not needed for mics (≥ 16 kHz).
 */
export class Downsampler {
  private pos = 0;
  private last = 0;
  readonly inRate: number;
  readonly outRate: number;
  constructor(inRate: number, outRate = 16000) {
    this.inRate = inRate;
    this.outRate = outRate;
  }
  process(input: Float32Array): Int16Array {
    const ratio = this.inRate / this.outRate;
    if (ratio <= 1) return floatToInt16(input);
    const out: number[] = [];
    let p = this.pos;
    while (p < input.length) {
      const i = Math.floor(p);
      const frac = p - i;
      const a = i - 1 < 0 ? this.last : input[i - 1];
      const bv = input[i];
      out.push(a + (bv - a) * frac);
      p += ratio;
    }
    this.pos = p - input.length;
    this.last = input.length ? input[input.length - 1] : this.last;
    return floatToInt16(Float32Array.from(out));
  }
}

export function floatToInt16(x: Float32Array): Int16Array {
  const out = new Int16Array(x.length);
  for (let i = 0; i < x.length; i++) {
    const s = Math.max(-1, Math.min(1, x[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

/** RMS of int16 samples on the same scale the backend VAD uses (BITEME_VOICE_VAD_RMS, default 500). */
export function rms16(x: Int16Array): number {
  if (!x.length) return 0;
  let s = 0;
  for (let i = 0; i < x.length; i++) s += x[i] * x[i];
  return Math.sqrt(s / x.length);
}

/** 0..1 display level from int16 RMS (log-ish so quiet speech still moves the ring). */
export const levelFromRms = (r: number) => Math.max(0, Math.min(1, Math.log10(1 + r / 60) / 2.2));

export type VadEvent = "speech_start" | "speech_end" | null;
/**
 * Energy VAD with hangover. While the assistant is speaking the threshold is raised (echo after cancellation is
 * usually quieter than the user) and more consecutive loud frames are needed before a barge-in fires.
 */
export class Vad {
  speaking = false;
  private loud = 0;
  private quietMs = 0;
  readonly opts: { rms: number; playbackRms: number; startFrames: number; playbackStartFrames: number; endMs: number };
  constructor(opts = { rms: 500, playbackRms: 1400, startFrames: 2, playbackStartFrames: 4, endMs: 700 }) {
    this.opts = opts;
  }
  push(rms: number, frameMs: number, playback: boolean): VadEvent {
    const th = playback ? this.opts.playbackRms : this.opts.rms;
    const need = playback ? this.opts.playbackStartFrames : this.opts.startFrames;
    if (rms >= th) {
      this.loud += 1;
      this.quietMs = 0;
      if (!this.speaking && this.loud >= need) { this.speaking = true; return "speech_start"; }
    } else {
      this.loud = 0;
      if (this.speaking) {
        this.quietMs += frameMs;
        if (this.quietMs >= this.opts.endMs) { this.speaking = false; this.quietMs = 0; return "speech_end"; }
      }
    }
    return null;
  }
  reset() { this.speaking = false; this.loud = 0; this.quietMs = 0; }
}
