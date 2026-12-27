export const kcalRange = (lo: number, hi: number) => `${Math.round(lo)}–${Math.round(hi)} kcal`;
export const greeting = (d = new Date()) => {
  const h = d.getHours();
  return h < 5 ? "Up late" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
};
export const slotLabel = (s: string) => ({ breakfast: "Breakfast", lunch: "Lunch", snack: "Snack", dinner: "Dinner" } as Record<string, string>)[s] || s;
export const tierLabel: Record<string, string> = {
  declared: "Declared by restaurant", reference: "Reference recipe", estimated: "Rough estimate", user: "Your entry",
};
export const LANGS: { code: string; label: string; native: string }[] = [
  { code: "en-IN", label: "English", native: "English" }, { code: "hi-IN", label: "Hindi", native: "हिन्दी" },
  { code: "ta-IN", label: "Tamil", native: "தமிழ்" }, { code: "te-IN", label: "Telugu", native: "తెలుగు" },
  { code: "kn-IN", label: "Kannada", native: "ಕನ್ನಡ" }, { code: "ml-IN", label: "Malayalam", native: "മലയാളം" },
  { code: "bn-IN", label: "Bengali", native: "বাংলা" }, { code: "mr-IN", label: "Marathi", native: "मराठी" },
  { code: "gu-IN", label: "Gujarati", native: "ગુજરાતી" }, { code: "pa-IN", label: "Punjabi", native: "ਪੰਜਾਬੀ" },
  { code: "od-IN", label: "Odia", native: "ଓଡ଼ିଆ" },
];
export const haptic = (ms = 12) => { try { navigator.vibrate?.(ms); } catch { /* unsupported */ } };
