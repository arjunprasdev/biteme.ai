const env = import.meta.env;
// VITE_API_URL is accepted as an alias so older env files keep working.
export const API_BASE = ((env.VITE_API_BASE ?? env.VITE_API_URL) as string | undefined)?.replace(/\/$/, "") ?? "";
export const SUPABASE_URL = (env.VITE_SUPABASE_URL as string | undefined)?.trim() || undefined;
export const SUPABASE_ANON_KEY =
  (env.VITE_SUPABASE_ANON_KEY as string | undefined)?.trim()
  || (env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined)?.trim()
  || undefined;
const forcedDemo = env.VITE_DEMO_MODE === "true";
const hasSupabaseUrl = Boolean(SUPABASE_URL);
const hasSupabaseKey = Boolean(SUPABASE_ANON_KEY);
const validSupabaseUrl = (() => {
  if (!SUPABASE_URL) return false;
  try {
    const { protocol, hostname } = new URL(SUPABASE_URL);
    return (protocol === "https:" || protocol === "http:") && Boolean(hostname);
  } catch {
    return false;
  }
})();
export const SUPABASE_CONFIG_ERROR = forcedDemo ? null
  : hasSupabaseUrl !== hasSupabaseKey ? "Set both VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY (or VITE_SUPABASE_PUBLISHABLE_KEY)."
  : hasSupabaseUrl && !validSupabaseUrl ? "VITE_SUPABASE_URL must be a valid http(s) project URL."
  : null;
export const DEMO_MODE = forcedDemo || (!hasSupabaseUrl && !hasSupabaseKey);

export const LANGUAGES: { code: string; label: string; native: string }[] = [
  { code: "auto", label: "Auto-detect", native: "Auto" },
  { code: "en-IN", label: "English", native: "English" },
  { code: "hi-IN", label: "Hindi", native: "हिन्दी" },
  { code: "ta-IN", label: "Tamil", native: "தமிழ்" },
  { code: "te-IN", label: "Telugu", native: "తెలుగు" },
  { code: "kn-IN", label: "Kannada", native: "ಕನ್ನಡ" },
  { code: "ml-IN", label: "Malayalam", native: "മലയാളം" },
  { code: "bn-IN", label: "Bengali", native: "বাংলা" },
  { code: "mr-IN", label: "Marathi", native: "मराठी" },
  { code: "gu-IN", label: "Gujarati", native: "ગુજરાતી" },
  { code: "pa-IN", label: "Punjabi", native: "ਪੰਜਾਬੀ" },
  { code: "od-IN", label: "Odia", native: "ଓଡ଼ିଆ" },
];
