import { House, BookOpen, Mic, Sprout, UserRound } from "lucide-react";
import HabitsPage from "./features/habits/HabitsPage";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { createContext, useContext, useEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { LogoMark } from "./components/ui";
import CookPage from "./features/cook/CookPage";
import HomePage from "./features/home/HomePage";
import MePage from "./features/me/MePage";
import Onboarding from "./features/onboarding/Onboarding";
import ScanPage from "./features/scan/ScanPage";
import TodayPage from "./features/today/TodayPage";
import VoiceOverlay from "./features/voice/VoiceOverlay";
import { api } from "./lib/api";

const VoiceCtx = createContext<{ open: (ctx?: string) => void }>({ open: () => {} });
export const useVoice = () => useContext(VoiceCtx);

export default function App() {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const today = useQuery({ queryKey: ["today"], queryFn: api.today, enabled: !!me.data?.profile?.onboarded, refetchInterval: 60_000 });
  const [voice, setVoice] = useState<string | null>(null);
  const loc = useLocation();
  const nav = useNavigate();
  const qc = useQueryClient();

  // Notification taps arrive as /today?log=<id>; the service worker also posts a message if the app is open.
  useEffect(() => {
    const h = (e: MessageEvent) => { if (e.data?.type === "open-url") nav(e.data.url); };
    navigator.serviceWorker?.addEventListener("message", h);
    return () => navigator.serviceWorker?.removeEventListener("message", h);
  }, [nav]);

  if (me.isLoading) return <div className="app" style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}><motion.div animate={{ scale: [1, 1.08, 1] }} transition={{ repeat: Infinity, duration: 1.4 }}><LogoMark size={72} /></motion.div></div>;
  if (me.error) return (
    <div className="app" style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
      <div className="card stack" style={{ alignItems: "center", textAlign: "center" }}>
        <LogoMark size={56} />
        <b>Couldn't reach BiteMe.ai</b>
        <span className="sub">{(me.error as Error).message}</span>
        <button className="btn btn-primary" onClick={() => me.refetch()} disabled={me.isFetching}>{me.isFetching ? "Retrying…" : "Try again"}</button>
      </div>
    </div>
  );
  if (!me.data?.profile?.onboarded) return <div className="app"><Onboarding userId={me.data?.user_id??"anonymous"} onDone={() => qc.invalidateQueries({ queryKey: ["me"] })} /></div>;

  const pending = today.data?.pending_followups.length ?? 0;
  return (
    <VoiceCtx.Provider value={{ open: (c) => setVoice(c ?? "general") }}>
      <div className="app">
        <AnimatePresence mode="wait">
          <motion.div key={loc.pathname} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.28 }}>
            <Routes location={loc}>
              <Route path="/" element={<HomePage />} />
              <Route path="/scan" element={<ScanPage />} />
              <Route path="/cook" element={<CookPage />} />
              <Route path="/habits" element={<HabitsPage/>}/>
              <Route path="/today" element={<TodayPage />} />
              <Route path="/me" element={<MePage />} />
              <Route path="*" element={<HomePage />} />
            </Routes>
          </motion.div>
        </AnimatePresence>
      </div>
      <nav className="nav" aria-label="Main">
        <NavLink to="/" end><House size={20}/>Home</NavLink>
        <NavLink to="/scan"><BookOpen size={20}/>Eat Out</NavLink>
        <motion.button className="mic-fab" aria-label="Talk to BiteMe" whileTap={{ scale: 0.92 }} onClick={() => setVoice("general")}><Mic/></motion.button>
        <NavLink to="/habits"><Sprout size={20}/>Habits{pending > 0 && <i className="dot" />}</NavLink>
        <NavLink to="/me"><UserRound size={20}/>Me</NavLink>
      </nav>
      <AnimatePresence>{voice && <VoiceOverlay key="voice" preferredLanguage={me.data.profile?.preferred_language} onClose={() => { setVoice(null); for(const key of ["today","habits","timeline","next"]) void qc.invalidateQueries({queryKey:[key]}); }} />}</AnimatePresence>
    </VoiceCtx.Provider>
  );
}
