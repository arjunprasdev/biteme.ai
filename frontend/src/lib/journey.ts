import { useSyncExternalStore, type SetStateAction } from "react";
import { useLocation, useNavigate } from "react-router-dom";

// Keep small drafts on the browser entry that owns them, not in a global "last screen".
// Router navigation creates checkpoints; typing edits the current entry in place.
let revision = 0;
const listeners = new Set<() => void>();
const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
};

export function useJourney<T>(field: string, initial: T, checkpoint = false) {
  const location = useLocation();
  const navigate = useNavigate();
  useSyncExternalStore(subscribe, () => revision);
  const state = window.history.state?.usr;
  const value: T = state?.draft && field in state.draft ? state.draft[field] : initial;
  function set(update: SetStateAction<T>, push = checkpoint) {
    const history = window.history;
    if (window.location.pathname !== location.pathname) return;
    const current = history.state?.usr ?? {};
    const previous = current.draft && field in current.draft ? current.draft[field] : initial;
    const next = typeof update === "function" ? (update as (v: T) => T)(previous) : update;
    const userState = { ...current, draft: { ...current.draft, [field]: next } };
    if (push && !Object.is(previous, next)) {
      if (!(field in (current.draft ?? {}))) {
        history.replaceState(
          { ...history.state, usr: { ...current, draft: { ...current.draft, [field]: previous } } },
          "",
        );
      }
      if ((next === null || next === false) && current.opened === field) {
        navigate(-1);
      } else {
        navigate(location.pathname + location.search + location.hash, {
          state: { ...userState, opened: field },
        });
      }
    } else {
      history.replaceState({ ...history.state, usr: userState }, "");
      revision++;
      listeners.forEach((fn) => fn());
    }
  }
  return [value, set] as const;
}
