import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import MascotLab from "./dev/MascotLab";
import { ToastProvider } from "./components/ui";
import { registerSW } from "./lib/push";
import { ensureSession } from "./lib/supabase";
import "./styles/global.css";

const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 20_000, retry: 1, refetchOnWindowFocus: true } } });

void registerSW().catch(() => undefined);
ensureSession()
  .catch((e) => console.error("auth", e))
  .finally(() => {
    const lab = import.meta.env.DEV && new URLSearchParams(location.search).has("lab");
    createRoot(document.getElementById("root")!).render(
      lab ? <MascotLab /> : <StrictMode>
        <QueryClientProvider client={qc}>
          <BrowserRouter>
            <ToastProvider><App /></ToastProvider>
          </BrowserRouter>
        </QueryClientProvider>
      </StrictMode>,
    );
  });
