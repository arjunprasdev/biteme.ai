/** F7: one voice entry point. The nav mic (and useVoice().open) dispatch this; <VoiceLounge /> listens. */
export const VOICE_OPEN_EVENT = "biteme:voice-open";

export function openVoiceLounge(context?: string): void {
  window.dispatchEvent(new CustomEvent(VOICE_OPEN_EVENT, { detail: { context: context ?? "general" } }));
}
