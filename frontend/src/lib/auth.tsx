import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Session } from "@supabase/supabase-js";
import { supabase } from "./supabase";
import { api } from "./api";
import type { Me } from "./types";

interface AuthState { session: Session | null; me: Me | undefined; loading: boolean; error: string | null; refresh: () => void; reset: () => Promise<void> }
const Ctx = createContext<AuthState>({ session: null, me: undefined, loading: false, error: null, refresh: () => {}, reset: async () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [booting, setBooting] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();

  useEffect(() => {
    let alive = true;
    (async () => {
      const { data } = await supabase.auth.getSession();
      let s = data.session;
      if (!s) {
        // Anonymous sign-in: no login screen, RLS still applies (ARCHITECTURE.md G1)
        const r = await supabase.auth.signInAnonymously();
        if (r.error) setError(`Sign-in failed: ${r.error.message}. Enable anonymous sign-ins in Supabase.`);
        s = r.data.session;
      }
      if (alive) { setSession(s); setBooting(false); }
    })();
    const { data: sub } = supabase.auth.onAuthStateChange((_e, s) => setSession(s));
    return () => { alive = false; sub.subscription.unsubscribe(); };
  }, []);

  const me = useQuery({ queryKey: ["me"], queryFn: api.me, enabled: !!session, retry: 1 });
  const refresh = useCallback(() => { qc.invalidateQueries({ queryKey: ["me"] }); }, [qc]);
  const reset = useCallback(async () => { await supabase.auth.signOut(); qc.clear(); location.href = "/"; }, [qc]);

  return (
    <Ctx.Provider value={{ session, me: me.data, loading: booting || (!!session && me.isLoading),
      error: error || (me.error ? (me.error as Error).message : null), refresh, reset }}>
      {children}
    </Ctx.Provider>
  );
}
export const useAuth = () => useContext(Ctx);
