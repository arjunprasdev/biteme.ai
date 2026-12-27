import { createClient } from "@supabase/supabase-js";
import { env, isConfigured } from "./env";

export const supabase = isConfigured
  ? createClient(env.supabaseUrl, env.supabaseAnonKey, { auth: { persistSession: true, autoRefreshToken: true } })
  : (null as unknown as ReturnType<typeof createClient>);
