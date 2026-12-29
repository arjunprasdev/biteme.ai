import { useState, type FormEvent } from "react";
import { Brand } from "../../components/ui";
import { supabase } from "../../lib/supabase";

type Provider = "google" | "github";

export default function AuthScreen() {
  const [mode, setMode] = useState<"sign-in" | "sign-up">("sign-in");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<Provider | "email" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function oauth(provider: Provider) {
    if (!supabase) {
      setError("Supabase authentication is not configured.");
      return;
    }
    setBusy(provider);
    setError(null);
    const { error: authError } = await supabase.auth.signInWithOAuth({
      provider,
      options: { redirectTo: window.location.origin },
    });
    if (authError) {
      setError(authError.message);
      setBusy(null);
    }
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!supabase) {
      setError("Supabase authentication is not configured.");
      return;
    }
    setBusy("email");
    setError(null);
    setMessage(null);
    const result = mode === "sign-in"
      ? await supabase.auth.signInWithPassword({ email, password })
      : await supabase.auth.signUp({ email, password, options: { emailRedirectTo: window.location.origin } });
    if (result.error) setError(result.error.message);
    else if (mode === "sign-up" && !result.data.session) setMessage("Check your email to verify your account, then sign in.");
    setBusy(null);
  }

  return (
    <main className="auth-page">
      <section className="auth-card card stack" aria-labelledby="auth-title">
        <Brand />
        <div className="stack" style={{ gap: 6 }}>
          <h1 id="auth-title" className="page-title">{mode === "sign-in" ? "Welcome back" : "Create your account"}</h1>
          <p className="sub">Sign in to keep your meals, preferences, and progress with you.</p>
        </div>
        <div className="stack">
          <button className="btn btn-soft" type="button" disabled={busy !== null} onClick={() => void oauth("google")}>
            {busy === "google" ? "Connecting…" : "Continue with Google"}
          </button>
          <button className="btn btn-soft" type="button" disabled={busy !== null} onClick={() => void oauth("github")}>
            {busy === "github" ? "Connecting…" : "Continue with GitHub"}
          </button>
        </div>
        <div className="auth-divider" aria-hidden="true"><span>or</span></div>
        <form className="stack" onSubmit={(e) => void submit(e)}>
          <label className="field">Email address<input className="input" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          <label className="field">Password<input className="input" type="password" autoComplete={mode === "sign-in" ? "current-password" : "new-password"} minLength={6} required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
          <button className="btn btn-primary" disabled={busy !== null}>{busy === "email" ? "Please wait…" : mode === "sign-in" ? "Sign in with email" : "Create account"}</button>
        </form>
        {message && <p className="auth-message" role="status">{message}</p>}
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="text-link" type="button" onClick={() => { setMode(mode === "sign-in" ? "sign-up" : "sign-in"); setError(null); setMessage(null); }}>
          {mode === "sign-in" ? "New here? Create an account" : "Already have an account? Sign in"}
        </button>
      </section>
    </main>
  );
}
