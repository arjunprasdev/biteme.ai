import AssistantPanel from "./features/v3/AssistantPanel";
import PersonalV3 from "./features/v3/PersonalV3";
import VoiceLounge from "./features/v3/VoiceLounge";
import V3Route from "./features/v3/V3Route";
import RuntimeFoundation from "./components/RuntimeFoundation";
import { useJourney } from "./lib/journey";
import { english } from "./i18n/en";
import { House, BookOpen, Mic, Sprout, UserRound } from "lucide-react";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { createContext, lazy, Suspense, useContext, useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useParams, useLocation, useNavigate } from "react-router-dom";
import { Scene } from "./design-system/Food";
import { LogoMark } from "./components/ui";
import AuthScreen from "./features/auth/AuthScreen";
import { DEMO_MODE } from "./lib/config";
import { supabase } from "./lib/supabase";
import type { Session } from "@supabase/supabase-js";

import HomePage from "./features/home/HomePage";

import Onboarding from "./features/onboarding/Onboarding";

import { api } from "./lib/api";

import EnvelopeView from "./components/Envelope";
function SavedRecommendation() {
  const { id } = useParams();
  const query = useQuery({ queryKey: ["recommendation", id], queryFn: () => api.recommendation(id!) });
  if (query.isError)
    return (
      <section role="alert">
        <p>Could not load this recommendation.</p>
        <button onClick={() => query.refetch()}>Retry</button>
      </section>
    );
  return query.data ? (
    <EnvelopeView env={query.data} />
  ) : (
    <div className="shimmer" role="status" aria-label="Loading recommendation" />
  );
}
const CookPage = lazy(() => import("./features/cook/CookPage"));
const MePage = lazy(() => import("./features/me/MePage"));
const ScanPage = lazy(() => import("./features/scan/ScanPage"));
const TodayPage = lazy(() => import("./features/today/TodayPage"));
const VoiceOverlay = lazy(() => import("./features/voice/VoiceOverlay"));
const HabitsPage = lazy(() => import("./features/habits/HabitsPageRedesigned"));
const VoiceCtx = createContext<{ open: (ctx?: string) => void }>({ open: () => {} });
export const useVoice = () => useContext(VoiceCtx);

export default function App() {
  const [authReady, setAuthReady] = useState(DEMO_MODE);
  const [session, setSession] = useState<Session | null>(null);
  useEffect(() => {
    if (DEMO_MODE) return;
    if (!supabase) {
      setAuthReady(true);
      return;
    }
    let active = true;
    void supabase.auth.getSession().then(({ data }) => {
      if (active) { setSession(data.session); setAuthReady(true); }
    }).catch(() => { if (active) setAuthReady(true); });
    const { data: listener } = supabase.auth.onAuthStateChange((_event, next) => setSession(next));
    return () => { active = false; listener.subscription.unsubscribe(); };
  }, []);
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, enabled: authReady && (DEMO_MODE || !!session) });
  const today = useQuery({
    queryKey: ["today"],
    queryFn: api.today,
    enabled: authReady && (DEMO_MODE || !!session) && !!me.data?.profile?.onboarded,
    refetchInterval: 60_000,
  });
  const [voice, setVoice] = useJourney<string | null>("voice", null, true);
  const loc = useLocation();
  const nav = useNavigate();
  const qc = useQueryClient();

  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const change = () => setOnline(navigator.onLine);
    window.addEventListener("offline", change);
    window.addEventListener("online", change);
    return () => {
      window.removeEventListener("online", change);
      window.removeEventListener("offline", change);
    };
  }, []);
  // Notification taps arrive as /today?log=<id>; the service worker also posts a message if the app is open.
  useEffect(() => {
    const h = (e: MessageEvent) => {
      if (e.data?.type === "open-url") nav(e.data.url);
    };
    navigator.serviceWorker?.addEventListener("message", h);
    return () => navigator.serviceWorker?.removeEventListener("message", h);
  }, [nav]);

  if (!authReady)
    return (
      <div className="app" style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <motion.div animate={{ scale: [1, 1.08, 1] }} transition={{ repeat: Infinity, duration: 1.4 }}>
          <LogoMark size={72} />
        </motion.div>
      </div>
    );
  if (!DEMO_MODE && !session) return <AuthScreen />;
  if (!me.data && (me.error || !online))
    return (
      <div className="app" style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <div className="card stack" style={{ alignItems: "center", textAlign: "center" }}>
          <Scene name={online ? "error" : "offline"} />
          <b>{copy.couldnTReachBitemeAi}</b>
          <span className="sub">
            {me.error ? (me.error as Error).message : copy.youReOfflineReconnectToLoad}
          </span>
          <button className="btn btn-primary" onClick={() => me.refetch()} disabled={me.isFetching}>
            {me.isFetching ? copy.retrying : copy.tryAgain}
          </button>
        </div>
      </div>
    );
  if (!me.data?.profile?.onboarded)
    return (
      <div className="app">
        <Onboarding
          userId={me.data?.user_id ?? ""}
          onDone={() => qc.invalidateQueries({ queryKey: ["me"] })}
        />
      </div>
    );

  const pending = today.data?.pending_followups.length ?? 0;
  return (
    <VoiceCtx.Provider value={{ open: (c) => setVoice(c ?? "general") }}>
      <div className="app">
        <RuntimeFoundation />
        <VoiceLounge />
        <AssistantPanel />
        {!online && (
          <div role="status" className="insight focus">
            {copy.youReOfflineYourOpenForm}
          </div>
        )}
        <AnimatePresence mode="wait">
          <motion.div
            key={loc.pathname}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.28 }}
          >
            <Suspense
              fallback={
                <div className="shimmer" role="status" aria-label={copy.loading} style={{ height: 160 }} />
              }
            >
              <Routes location={loc}>
                <Route path="/" element={<V3Route screen="home" legacy={<HomePage />} />} />
                <Route path="/scan" element={<V3Route screen="scan" legacy={<ScanPage />} />} />
                <Route path="/cook" element={<V3Route screen="cook" legacy={<CookPage />} />} />
                <Route path="/habits" element={<HabitsPage />} />
                <Route path="/today" element={<V3Route screen="today" legacy={<TodayPage />} />} />
                <Route path="/you" element={<PersonalV3 />} />
                <Route path="/me" element={<MePage />} />
                <Route path="/reco/:id" element={<SavedRecommendation />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </motion.div>
        </AnimatePresence>
      </div>
      <nav className="nav" aria-label={copy.main}>
        <NavLink to="/" end>
          <House size={20} />
          {copy.home}
        </NavLink>
        <NavLink to="/scan">
          <BookOpen size={20} />
          {copy.eatOut}
        </NavLink>
        <motion.button
          className="mic-fab"
          aria-label={copy.talkToBiteme}
          whileTap={{ scale: 0.92 }}
          onClick={() => setVoice("general")}
        >
          <Mic />
        </motion.button>
        <NavLink to="/habits">
          <Sprout size={20} />
          {copy.habits}
          {pending > 0 && <i className="dot" />}
        </NavLink>
        <NavLink to="/me">
          <UserRound size={20} />
          {copy.me}
        </NavLink>
      </nav>
      <Suspense fallback={null}>
        <AnimatePresence>
          {voice && (
            <VoiceOverlay
              key="voice"
              preferredLanguage={me.data.profile?.preferred_language}
              onClose={() => {
                setVoice(null);
                for (const key of ["today", "habits", "timeline", "next"])
                  void qc.invalidateQueries({ queryKey: [key] });
              }}
            />
          )}
        </AnimatePresence>
      </Suspense>
    </VoiceCtx.Provider>
  );
}

const copy = english.App;

