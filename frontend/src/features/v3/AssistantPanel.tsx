import { lazy, Suspense, useState } from "react";
import LocationBoot from "../../components/personal/LocationBoot";
import "../../components/personal/personal.css";
import { RUNTIME_ENABLED } from "../../lib/runtime/flags";

// F7: the chat panel (task stream, cards, reducer) is fetched on the first "Ask" tap.
const AssistantView = lazy(() => import("./AssistantView"));

/** Text assistant launcher + panel, mounted once after <VoiceLounge />. Hidden when the flag is off. */
export default function AssistantPanel() {
  const [loaded, setLoaded] = useState(false);
  if (!RUNTIME_ENABLED) return null;
  const launcher = (busy: boolean) => (
    <button type="button" className="as-fab" aria-label="Ask BiteMe.ai (text)" aria-busy={busy || undefined}
      disabled={busy} onClick={() => setLoaded(true)}>Ask</button>
  );
  return (
    <>
      <LocationBoot />
      {loaded ? <Suspense fallback={launcher(true)}><AssistantView /></Suspense> : launcher(false)}
    </>
  );
}
