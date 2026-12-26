import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import { DEMO_MODE, SUPABASE_ANON_KEY, SUPABASE_URL } from "./config";

export const supabase: SupabaseClient | null =
  !DEMO_MODE && SUPABASE_URL && SUPABASE_ANON_KEY ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY) : null;

/** Anonymous sign-in keeps onboarding friction at zero; the account can be linked to email later. */
export async function ensureSession(): Promise<string | null> {
  if (!supabase) return null;
  const { data } = await supabase.auth.getSession();
  if (data.session) return data.session.access_token;
  const { data: d2, error } = await supabase.auth.signInAnonymously();
  if (error) throw error;
  return d2.session?.access_token ?? null;
}

export async function accessToken(): Promise<string | null> {
  if (!supabase) return null;
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? (await ensureSession());
}
