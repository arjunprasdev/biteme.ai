import type { ReactNode } from "react";
import { RUNTIME_ENABLED } from "../../lib/runtime/flags";
import CookV3 from "./CookV3";
import HomePicksV3 from "./HomePicksV3";
import MenuScanV3 from "./MenuScanV3";
import TodayV3 from "./TodayV3";

/**
 * Route wrapper: with VITE_RUNTIME_V3 off, renders the existing screen unchanged. With it on, the v3 surface
 * comes first; Home/Cook/Scan keep the classic screen in a collapsed section, Today keeps it below.
 */
export default function V3Route({ screen, legacy }: { screen: "home" | "cook" | "today" | "scan"; legacy: ReactNode }) {
  if (!RUNTIME_ENABLED) return <>{legacy}</>;
  if (screen === "today") return (<><TodayV3 />{legacy}</>);
  return (
    <>
      {screen === "home" ? <HomePicksV3 /> : screen === "cook" ? <CookV3 /> : <MenuScanV3 />}
      <details className="card">
        <summary>Classic view</summary>
        {legacy}
      </details>
    </>
  );
}
