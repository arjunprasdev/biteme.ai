import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import { DEMO_MODE, SUPABASE_ANON_KEY, SUPABASE_CONFIG_ERROR, SUPABASE_URL } from "./config";

export const supabase: SupabaseClient | null =
  !DEMO_MODE && !SUPABASE_CONFIG_ERROR && SUPABASE_URL && SUPABASE_ANON_KEY
    ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY)
    : null;

function requireSupabase(): SupabaseClient {
  if (SUPABASE_CONFIG_ERROR) throw new Error(SUPABASE_CONFIG_ERROR);
  if (!supabase) throw new Error("Supabase authentication is not configured.");
  return supabase;
}

export async function currentAccessToken(): Promise<string | null> {
  const client = requireSupabase();
  const { data, error: sessionError } = await client.auth.getSession();
  if (sessionError) throw new Error(`Couldn't restore the Supabase session: ${sessionError.message}`);
  return data.session?.access_token ?? null;
}

/** Returns the existing authenticated session token. Login is explicit and never anonymous. */
export async function ensureSession(): Promise<string | null> {
  if (DEMO_MODE) return null;
  return currentAccessToken();
}

export async function accessToken(): Promise<string | null> {
  if (DEMO_MODE) return null;
  const client = requireSupabase();
  const { data, error } = await client.auth.getSession();
  if (error) throw new Error(`Couldn't restore the Supabase session: ${error.message}`);
  return data.session?.access_token ?? null;
}
