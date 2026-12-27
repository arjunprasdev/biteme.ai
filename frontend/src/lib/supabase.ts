import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import { DEMO_MODE, SUPABASE_ANON_KEY, SUPABASE_CONFIG_ERROR, SUPABASE_URL } from "./config";

export const supabase: SupabaseClient | null =
  !DEMO_MODE && !SUPABASE_CONFIG_ERROR && SUPABASE_URL && SUPABASE_ANON_KEY
    ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY)
    : null;

let pendingSignIn: Promise<string> | null = null;

function requireSupabase(): SupabaseClient {
  if (SUPABASE_CONFIG_ERROR) throw new Error(SUPABASE_CONFIG_ERROR);
  if (!supabase) throw new Error("Supabase authentication is not configured.");
  return supabase;
}

async function createAnonymousSession(): Promise<string> {
  const client = requireSupabase();
  const { data, error: sessionError } = await client.auth.getSession();
  if (sessionError) throw new Error(`Couldn't restore the Supabase session: ${sessionError.message}`);
  if (data.session?.access_token) return data.session.access_token;

  const { data: result, error } = await client.auth.signInAnonymously();
  if (error) {
    throw new Error(
      `Supabase anonymous sign-in failed: ${error.message}. Enable anonymous sign-ins in Supabase Authentication settings.`,
    );
  }
  const token = result.session?.access_token;
  if (!token) {
    throw new Error("Supabase returned no session. Enable anonymous sign-ins in Supabase Authentication settings.");
  }
  return token;
}

/** Anonymous sign-in keeps onboarding friction at zero; the account can be linked to email later. */
export async function ensureSession(): Promise<string | null> {
  if (DEMO_MODE) return null;
  if (!pendingSignIn) {
    pendingSignIn = createAnonymousSession().finally(() => { pendingSignIn = null; });
  }
  return pendingSignIn;
}

export async function accessToken(): Promise<string | null> {
  if (DEMO_MODE) return null;
  const client = requireSupabase();
  const { data, error } = await client.auth.getSession();
  if (error) throw new Error(`Couldn't restore the Supabase session: ${error.message}`);
  return data.session?.access_token ?? (await ensureSession());
}
