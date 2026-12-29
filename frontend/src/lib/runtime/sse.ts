import type { EventEnvelope } from "./contracts";

/** Decodes one SSE frame. Returns null for frames without data (retry:, comments, pings). */
export function decodeFrame(frame: string): EventEnvelope | null {
  const data = frame
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).replace(/^ /, ""))
    .join("\n");
  if (!data) return null;
  const e = JSON.parse(data) as Partial<EventEnvelope>;
  if (e.v !== 1 || typeof e.task_id !== "string" || typeof e.type !== "string" || typeof e.seq !== "number"
      || !Number.isSafeInteger(e.seq) || e.seq < 1) {
    throw new Error("Invalid task event");
  }
  return { ...e, data: e.data && typeof e.data === "object" ? e.data : {} } as EventEnvelope;
}

/**
 * Reads an SSE body (fetch, so the Authorization header can be sent) and calls onEvent per event.
 * onEvent returns false to stop reading.
 */
export async function consume(
  stream: ReadableStream<Uint8Array>,
  onEvent: (e: EventEnvelope) => Promise<boolean>,
): Promise<void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let m: RegExpExecArray | null;
      while ((m = /\r?\n\r?\n/.exec(buffer))) {
        const frame = buffer.slice(0, m.index);
        buffer = buffer.slice(m.index + m[0].length);
        const e = decodeFrame(frame);
        if (e && !(await onEvent(e))) return;
      }
      if (done) {
        const tail = buffer.trim() ? decodeFrame(buffer) : null;
        if (tail) await onEvent(tail);
        return;
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
