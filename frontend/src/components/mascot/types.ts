export type MascotMode = "idle" | "listening" | "thinking" | "speaking" | "happy" | "gentle-concern";
export type LevelRef = { current: number };

/** Visual language (kept identical in the 3D and SVG versions):
 *  idle      – Saturn ring orbits slowly, happy ^^ eyes, gentle breathing.
 *  listening – leans toward you with a curious head-tilt, eyes OPEN wide, the ring rises into a halo
 *              that frames the face, and ripples flow INWARD at the rate of your voice.
 *  thinking  – eyes glance up, ring stands on edge and spins, beads race.
 *  speaking  – happy eyes, mouth opens with every syllable of the reply, body squash-and-stretches,
 *              ripples flow OUTWARD.
 *  happy     – a little hop and sparkle (after a successful log). */
export const MODE_LABEL: Record<MascotMode, string> = {
  "gentle-concern": "Try again",
  idle: "Tap to talk",
  listening: "I’m listening…",
  thinking: "Putting your next bite into words…",
  speaking: "Speaking",
  happy: "Logged!",
};
