import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@fontsource-variable/fredoka";
import "@fontsource-variable/nunito";
import "./styles/global.css";
import App from "./App";
import { AuthProvider } from "./lib/auth";
import { VoiceProvider } from "./features/voice/VoiceContext";
import { ToastProvider } from "./components/ui/Toast";
import { registerSW } from "./lib/push";
import { isConfigured } from "./lib/env";

const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, refetchOnWindowFocus: false } } });
registerSW()?.catch(() => {});

const Providers = ({ children }: { children: React.ReactNode }) =>
  isConfigured ? <AuthProvider>{children}</AuthProvider> : <>{children}</>;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <ToastProvider>
          <Providers>
            <VoiceProvider><App /></VoiceProvider>
          </Providers>
        </ToastProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>
);
