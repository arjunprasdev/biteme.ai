/** F7 — keyboard focus for F5/F6 overlays (same behaviour as v1's Sheet: initial focus, Tab trap, restore). */
export const FOCUSABLE =
  'a[href],button:not(:disabled),input:not(:disabled):not([type="hidden"]),select:not(:disabled),textarea:not(:disabled),summary,[tabindex]:not([tabindex="-1"])';

/**
 * Where Tab should go inside a trap of `count` items when focus is at `index` (-1 = not on an item).
 * null = let the browser move focus normally; -1 = focus the container (nothing focusable).
 */
export function trapStep(count: number, index: number, shift: boolean): number | null {
  if (count <= 0) return -1;
  if (index < 0) return shift ? count - 1 : 0;
  if (shift && index === 0) return count - 1;
  if (!shift && index === count - 1) return 0;
  return null;
}
