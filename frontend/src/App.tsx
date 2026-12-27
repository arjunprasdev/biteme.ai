import { Navigate, Route, Routes } from "react-router-dom";
import AppShell from "./components/layout/AppShell";
import Morph from "./components/morph/Morph";
import Onboarding from "./features/onboarding/Onboarding";
import Home from "./features/home/Home";
import ScanPage from "./features/scan/ScanPage";
import RecoPage from "./features/scan/RecoPage";
import MePage from "./features/me/MePage";
import Soon from "./features/soon/Soon";
import { useAuth } from "./lib/auth";
import { isConfigured } from "./lib/env";

function Splash({ msg }: { msg?: string }) {
  return (
    <div className="splash"><div className="stack center" style={{ gap: 12, textAlign: "center", padding: 24 }}>
      <Morph size={170} mode={msg ? "idle" : "thinking"} />
      <h2>BiteMe<span style={{ color: "var(--clay)" }}>.ai</span></h2>
      {msg ? <p className="notice notice--err" style={{ maxWidth: 380 }}>{msg}</p> : <p className="muted">Waking up…</p>}
    </div></div>
  );
}

export default function App() {
  const { me, loading, error } = useAuth();
  if (!isConfigured) return <Splash msg="Missing Supabase settings. Copy frontend/.env.example to .env and fill VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY." />;
  if (error) return <Splash msg={error} />;
  if (loading || !me) return <Splash />;
  const onboarded = me.profile.onboarded && !!me.goal;
  return (
    <Routes>
      <Route path="/onboarding" element={<Onboarding />} />
      <Route element={onboarded ? <AppShell /> : <Navigate to="/onboarding" replace />}>
        <Route index element={<Home />} />
        <Route path="/scan" element={<ScanPage />} />
        <Route path="/reco/:id" element={<RecoPage />} />
        <Route path="/me" element={<MePage />} />
        <Route path="/soon/:what" element={<Soon />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
