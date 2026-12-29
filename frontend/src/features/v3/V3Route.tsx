import type { ReactNode } from "react";
import { RUNTIME_ENABLED } from "../../lib/runtime/flags";
import CookV3 from "./CookV3";
import HomePicksV3 from "./HomePicksV3";
import TodayV3 from "./TodayV3";

/**
 * Route wrapper: with VITE_RUNTIME_V3 off, renders the existing screen unchanged. With it on, the v3 surface
 * comes first; Home/Cook keep the classic screen in a collapsed section, Today keeps it below (logging, history).
 */
export default function V3Route({ screen, legacy }: { screen: "home" | "cook" | "today"; legacy: ReactNode }) {
  if (!RUNTIME_ENABLED) return <>{legacy}</>;
  if (screen === "today") return (<><TodayV3 />{legacy}</>);
  return (
    <>
      {screen === "home" ? <HomePicksV3 /> : <CookV3 />}
      <details className="card">
        <summary>Classic view</summary>
        {legacy}
      </details>
    </>
  );
}
