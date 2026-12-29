import { lazy, Suspense, useEffect, useState } from "react";
import { RUNTIME_ENABLED } from "../../lib/runtime/flags";
import { VOICE_OPEN_EVENT } from "../../lib/voice/openLounge";

// F7: the lounge (WebSocket, mic, player, cards) is its own chunk, fetched on the first open request.
const LoungeView = lazy(() => import("./LoungeView"));

/**
 * Voice Lounge host, mounted once next to RuntimeFoundation. Renders nothing until the nav mic (or useVoice().open)
 * dispatches VOICE_OPEN_EVENT; F7 removed F5's separate floating launcher so there is one voice entry point.
 */
export default function VoiceLounge() {
  const [request, setRequest] = useState(0);
  useEffect(() => {
    if (!RUNTIME_ENABLED) return;
    const onOpen = () => setRequest((n) => n + 1);
    window.addEventListener(VOICE_OPEN_EVENT, onOpen);
    return () => window.removeEventListener(VOICE_OPEN_EVENT, onOpen);
  }, []);
  if (!RUNTIME_ENABLED || request === 0) return null;
  return (
    <Suspense fallback={<div className="f7-sr" role="status">Opening the Voice Lounge…</div>}>
      <LoungeView openRequest={request} />
    </Suspense>
  );
}
