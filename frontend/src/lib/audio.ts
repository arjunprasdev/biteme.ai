/** Mic capture + playback with a live 0..1 level written into a ref (read by the mascot every frame,
 *  so audio never causes React re-renders). */
export type LevelRef = { current: number };

function rmsLevel(an: AnalyserNode, buf: Float32Array<ArrayBuffer>): number {
  an.getFloatTimeDomainData(buf);
  let s = 0;
  for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i];
  return Math.min(1, Math.sqrt(s / buf.length) * 4.2);
}

let sharedCtx: AudioContext | null = null;
export function audioCtx(): AudioContext {
  if (!sharedCtx) sharedCtx = new (window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext)();
  if (sharedCtx.state === "suspended") void sharedCtx.resume();
  return sharedCtx;
}

export class Recorder {
  private stream?: MediaStream;
  private rec?: MediaRecorder;
  private chunks: Blob[] = [];
  private raf = 0;
  private heardSpeech = false;
  private quietSince = 0;
  readonly startedAt = Date.now();

  constructor(private level: LevelRef, private onAutoStop: () => void, private maxMs = 25000) {}

  async start(): Promise<void> {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m));
    this.rec = new MediaRecorder(this.stream, mime ? { mimeType: mime } : undefined);
    this.rec.ondataavailable = (e) => e.data.size && this.chunks.push(e.data);
    this.rec.start(250);
    const ctx = audioCtx();
    const an = ctx.createAnalyser();
    an.fftSize = 1024;
    ctx.createMediaStreamSource(this.stream).connect(an);
    const buf = new Float32Array(an.fftSize);
    const tick = () => {
      const l = rmsLevel(an, buf);
      this.level.current = this.level.current * 0.6 + l * 0.4;
      const now = Date.now();
      if (l > 0.12) { this.heardSpeech = true; this.quietSince = 0; }
      else if (this.heardSpeech) {
        this.quietSince ||= now;
        if (now - this.quietSince > 1400) return this.onAutoStop();
      }
      if (now - this.startedAt > this.maxMs) return this.onAutoStop();
      this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
  }

  async stop(): Promise<Blob> {
    cancelAnimationFrame(this.raf);
    this.level.current = 0;
    const rec = this.rec;
    if (!rec || rec.state === "inactive") return new Blob(this.chunks);
    const done = new Promise<void>((r) => (rec.onstop = () => r()));
    rec.stop();
    await done;
    this.stream?.getTracks().forEach((t) => t.stop());
    return new Blob(this.chunks, { type: rec.mimeType || "audio/webm" });
  }

  cancel(): void {
    cancelAnimationFrame(this.raf);
    this.level.current = 0;
    try { this.rec?.stop(); } catch { /* already stopped */ }
    this.stream?.getTracks().forEach((t) => t.stop());
  }
}

export interface Playback { done: Promise<void>; stop: () => void }

export async function playBase64(b64: string, mime: string, level: LevelRef): Promise<Playback> {
  const ctx = audioCtx();
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const audio = await ctx.decodeAudioData(bytes.buffer.slice(0) as ArrayBuffer).catch(() => {
    throw new Error(`Could not decode ${mime}`);
  });
  const src = ctx.createBufferSource();
  src.buffer = audio;
  const an = ctx.createAnalyser();
  an.fftSize = 1024;
  src.connect(an);
  an.connect(ctx.destination);
  const buf = new Float32Array(an.fftSize);
  let raf = 0;
  const tick = () => { level.current = level.current * 0.5 + rmsLevel(an, buf) * 0.5; raf = requestAnimationFrame(tick); };
  const done = new Promise<void>((resolve) => (src.onended = () => { cancelAnimationFrame(raf); level.current = 0; resolve(); }));
  src.start();
  raf = requestAnimationFrame(tick);
  return { done, stop: () => { try { src.stop(); } catch { /* ended */ } } };
}

/** Demo / no-TTS fallback: browser speech + a syllable-like synthetic level so the mascot still "talks". */
export function simulateSpeech(text: string, level: LevelRef): Playback {
  const ms = Math.min(9000, 600 + text.length * 52);
  let stopped = false;
  try {
    if ("speechSynthesis" in window) {
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "en-IN";
      u.rate = 1.05;
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(u);
    }
  } catch { /* no speech */ }
  const t0 = performance.now();
  let raf = 0;
  const done = new Promise<void>((resolve) => {
    const tick = (t: number) => {
      const e = t - t0;
      if (stopped || e > ms) { level.current = 0; return resolve(); }
      const syl = Math.abs(Math.sin(e / 95)) * (0.55 + 0.45 * Math.sin(e / 410)) * (Math.sin(e / 1700) > -0.85 ? 1 : 0.1);
      level.current = level.current * 0.55 + syl * 0.45 * 0.85;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  });
  return { done, stop: () => { stopped = true; cancelAnimationFrame(raf); try { window.speechSynthesis?.cancel(); } catch { /* */ } } };
}
