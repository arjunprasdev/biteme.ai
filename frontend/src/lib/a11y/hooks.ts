/** F7 — React hooks for the a11y helpers (pure logic lives in announce.ts / focusTrap.ts and is unit-tested). */
import { useEffect, useRef } from "react";
import { announce, nextAnnouncements, primeAnnouncer, type AnnounceState, type TurnLike } from "./announce";
import { FOCUSABLE, trapStep } from "./focusTrap";

/** Announces each finished turn once (see nextAnnouncements). */
export function useTurnAnnouncer(turns: TurnLike[], skipSpoken: boolean): void {
  const st = useRef<AnnounceState | null>(null);
  useEffect(() => {
    if (!st.current) { st.current = primeAnnouncer(turns); return; }
    const r = nextAnnouncements(st.current, turns, skipSpoken);
    st.current = r.state;
    if (r.messages.length) announce(r.messages.join(" "));
  }, [turns, skipSpoken]);
}

const visible = (el: HTMLElement) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);

/**
 * While `active`: focus `initial()` (or the first focusable, or the container), trap Tab if `modal` and this is the
 * top-most aria-modal element, and on deactivation return focus to whatever had it before (if still in the page).
 */
export function useFocusTrap(ref: { current: HTMLElement | null }, active: boolean,
  opts: { modal?: boolean; initial?: () => HTMLElement | null } = {}): void {
  useEffect(() => {
    if (!active) return;
    const root = ref.current;
    if (!root) return;
    const origin = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const first = opts.initial?.() ?? root.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? root).focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Tab" || opts.modal === false) return;
      const stack = document.querySelectorAll('[aria-modal="true"]');
      if (stack[stack.length - 1] !== root) return;
      const items = Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(visible);
      const to = trapStep(items.length, items.indexOf(document.activeElement as HTMLElement), e.shiftKey);
      if (to === null) return;
      e.preventDefault();
      (to < 0 ? root : items[to]).focus();
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      if (origin && origin.isConnected && !root.contains(origin)) origin.focus();
    };
  }, [active]);
}
