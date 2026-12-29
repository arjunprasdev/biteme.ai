import { lazy, Suspense, type ReactNode } from "react";
import { RUNTIME_ENABLED } from "../../lib/runtime/flags";

// F7: each v3 surface is its own chunk (the menu scanner is the largest), so the flag-off build and the first
// screen do not download the others.
const CookV3 = lazy(() => import("./CookV3"));
const HomePicksV3 = lazy(() => import("./HomePicksV3"));
const MenuScanV3 = lazy(() => import("./MenuScanV3"));
const TodayV3 = lazy(() => import("./TodayV3"));

const Loading = () => <div className="shimmer" role="status" aria-label="Loading" style={{ height: 160 }} />;

/**
 * Route wrapper: with VITE_RUNTIME_V3 off, renders the existing screen unchanged. With it on, the v3 surface
 * comes first; Home/Cook/Scan keep the classic screen in a collapsed section, Today keeps it below (so
 * /today?log=<id> from a notification still opens the follow-up sheet).
 */
export default function V3Route({ screen, legacy }: { screen: "home" | "cook" | "today" | "scan"; legacy: ReactNode }) {
  if (!RUNTIME_ENABLED) return <>{legacy}</>;
  if (screen === "today") return (<><Suspense fallback={<Loading />}><TodayV3 /></Suspense>{legacy}</>);
  return (
    <>
      <Suspense fallback={<Loading />}>
        {screen === "home" ? <HomePicksV3 /> : screen === "cook" ? <CookV3 /> : <MenuScanV3 />}
      </Suspense>
      <details className="card">
        <summary>Classic view</summary>
        {legacy}
      </details>
    </>
  );
}
