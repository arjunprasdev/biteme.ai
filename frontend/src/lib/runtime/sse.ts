import type { EventEnvelope } from './contracts';
export function decodeFrame(frame: string): EventEnvelope | null {
  const data = frame.split(/\r?\n/).filter(l => l.startsWith('data:')).map(l => l.slice(5).replace(/^ /, '')).join('\n');
  if (!data) return null;
  const e = JSON.parse(data) as EventEnvelope;
  if (e.v !== 1 || !Number.isSafeInteger(e.seq) || e.seq < 1 || typeof e.task_id !== 'string' || typeof e.type !== 'string') throw new Error('Invalid task event');
  return e;
}
export async function consume(stream: ReadableStream<Uint8Array>, onEvent: (e: EventEnvelope) => Promise<boolean>) {
  const reader = stream.getReader(), decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const {done, value} = await reader.read();
      buffer += decoder.decode(value, {stream: !done});
      let m: RegExpExecArray | null;
      while ((m = /\r?\n\r?\n/.exec(buffer))) {
        const frame = buffer.slice(0, m.index); buffer = buffer.slice(m.index + m[0].length);
        const e = decodeFrame(frame); if (e && !await onEvent(e)) return;
      }
      if (done) return;
    }
  } finally { await reader.cancel().catch(() => {}); reader.releaseLock(); }
}
