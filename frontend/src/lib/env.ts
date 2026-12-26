export const env = {
  apiUrl: (import.meta.env.VITE_API_URL as string) || "http://localhost:8000",
  supabaseUrl: import.meta.env.VITE_SUPABASE_URL as string,
  supabaseAnonKey: import.meta.env.VITE_SUPABASE_ANON_KEY as string,
  vapidPublicKey: import.meta.env.VITE_VAPID_PUBLIC_KEY as string | undefined,
};
export const isConfigured = Boolean(env.supabaseUrl && env.supabaseAnonKey);
