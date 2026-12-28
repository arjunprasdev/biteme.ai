import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "framer-motion";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import MascotLab from "./dev/MascotLab";
import { LogoMark, ToastProvider } from "./components/ui";
import { registerSW } from "./lib/push";
import { DEMO_MODE } from "./lib/config";
import { ensureSession } from "./lib/supabase";
import "./styles/global.css";

const qc = new QueryClient({
  defaultOptions: { queries: { staleTime: 20_000, retry: 1, refetchOnWindowFocus: true } },
});
const rootElement = document.getElementById("root");
if (!rootElement) throw new Error("Missing #root element");
const root = createRoot(rootElement);
const lab = import.meta.env.DEV && new URLSearchParams(location.search).has("lab");

void registerSW().catch((e) => console.error("service worker registration failed", e));

function renderApp() {
  root.render(
    lab ? (
      <MascotLab />
    ) : (
      <StrictMode>
        <QueryClientProvider client={qc}>
          <BrowserRouter>
            <MotionConfig reducedMotion="user">
              <ToastProvider>
                <App />
              </ToastProvider>
            </MotionConfig>
          </BrowserRouter>
        </QueryClientProvider>
      </StrictMode>
    ),
  );
}

async function bootstrap() {
  root.render(
    <div className="app" style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
      <div className="splash-brand" role="status" aria-label="Starting BiteMe.ai">
        <LogoMark size={64} />
      </div>
    </div>,
  );
  try {
    const token = await ensureSession();
    if (!DEMO_MODE && !token) throw new Error("Supabase sign-in returned no access token.");
    renderApp();
  } catch (e) {
    const message = e instanceof Error ? e.message : String(e);
    root.render(
      <div className="app" style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <div className="card stack" role="alert">
          <h1 className="page-title">Couldn't sign in</h1>
          <p className="sub">{message}</p>
          <p className="muted">
            Check the Supabase project URL and public key. Anonymous sign-ins must be enabled in
            Authentication settings.
          </p>
          <button className="btn btn-primary" onClick={() => void bootstrap()}>
            Try again
          </button>
        </div>
      </div>,
    );
  }
}

void bootstrap();
