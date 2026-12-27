/** Push-to-talk recorder (Saaras REST limit is 30 s; we cap at 25 s) with a live level meter. */
export class Recorder {
  private rec?: MediaRecorder; private stream?: MediaStream; private chunks: BlobPart[] = [];
  private ctx?: AudioContext; private raf = 0; private timer = 0;
  constructor(private onLevel: (v: number) => void, private maxMs = 25000) {}

  static supported() { return typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia; }

  async start(onAutoStop?: () => void) {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"].find((m) => MediaRecorder.isTypeSupported?.(m));
    this.rec = new MediaRecorder(this.stream, mime ? { mimeType: mime } : undefined);
    this.chunks = [];
    this.rec.ondataavailable = (e) => e.data.size && this.chunks.push(e.data);
    this.rec.start(250);
    this.ctx = new AudioContext();
    const an = this.ctx.createAnalyser(); an.fftSize = 512;
    this.ctx.createMediaStreamSource(this.stream).connect(an);
    const buf = new Uint8Array(an.fftSize);
    const tick = () => {
      an.getByteTimeDomainData(buf);
      let s = 0; for (const v of buf) s += ((v - 128) / 128) ** 2;
      this.onLevel(Math.min(1, Math.sqrt(s / buf.length) * 4));
      this.raf = requestAnimationFrame(tick);
    };
    tick();
    this.timer = window.setTimeout(() => onAutoStop?.(), this.maxMs);
  }

  async stop(): Promise<Blob> {
    clearTimeout(this.timer); cancelAnimationFrame(this.raf); this.onLevel(0);
    const rec = this.rec;
    if (!rec) return new Blob();
    const done = new Promise<void>((r) => (rec.onstop = () => r()));
    if (rec.state !== "inactive") rec.stop();
    await done;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close();
    return new Blob(this.chunks, { type: (rec.mimeType || "audio/webm").split(";")[0] });
  }
}

/** Plays base64 WAV and reports output level (drives the morph while BiteMe speaks). */
let sharedCtx: AudioContext | undefined;
export function unlockAudio() {
  sharedCtx = sharedCtx || new AudioContext();
  if (sharedCtx.state === "suspended") sharedCtx.resume();
}
export function playB64(b64: string, onLevel: (v: number) => void): { done: Promise<void>; stop: () => void } {
  unlockAudio();
  const ctx = sharedCtx!;
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  let src: AudioBufferSourceNode | undefined; let raf = 0; let stopped = false;
  const done = (async () => {
    const buf = await ctx.decodeAudioData(bytes.buffer.slice(0));
    if (stopped) return;
    src = ctx.createBufferSource(); src.buffer = buf;
    const an = ctx.createAnalyser(); an.fftSize = 512;
    src.connect(an); an.connect(ctx.destination);
    const data = new Uint8Array(an.fftSize);
    const tick = () => {
      an.getByteTimeDomainData(data);
      let s = 0; for (const v of data) s += ((v - 128) / 128) ** 2;
      onLevel(Math.min(1, Math.sqrt(s / data.length) * 5));
      raf = requestAnimationFrame(tick);
    };
    tick();
    await new Promise<void>((r) => { src!.onended = () => r(); src!.start(); });
    cancelAnimationFrame(raf); onLevel(0);
  })();
  return { done, stop: () => { stopped = true; try { src?.stop(); } catch { /* already stopped */ } cancelAnimationFrame(raf); onLevel(0); } };
}
