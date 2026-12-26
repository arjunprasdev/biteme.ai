import { AnimatePresence } from "framer-motion";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import VoiceOverlay from "./VoiceOverlay";

export interface VoiceOpenOpts { recommendationSessionId?: string; startCapture?: boolean }
const Ctx = createContext<{ open: (o?: VoiceOpenOpts) => void }>({ open: () => {} });

export function VoiceProvider({ children }: { children: ReactNode }) {
  const [opts, setOpts] = useState<VoiceOpenOpts | null>(null);
  const open = useCallback((o: VoiceOpenOpts = {}) => setOpts(o), []);
  return (
    <Ctx.Provider value={{ open }}>
      {children}
      <AnimatePresence>{opts && <VoiceOverlay key="voice" opts={opts} onClose={() => setOpts(null)} />}</AnimatePresence>
    </Ctx.Provider>
  );
}
export const useVoice = () => useContext(Ctx);
