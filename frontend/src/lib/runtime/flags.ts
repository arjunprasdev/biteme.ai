import { DEMO_MODE } from "../config";

/** Opt-in until the v3 runtime is installed on the same authenticated API (see HANDOFF-F1). */
export const RUNTIME_ENABLED: boolean = import.meta.env.VITE_RUNTIME_V3 === "true" && !DEMO_MODE;
