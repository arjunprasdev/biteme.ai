import { defineConfig } from "@playwright/test";
export default defineConfig({
  reporter: "list",
  testDir: "./tests",
  testMatch: "**/*.spec.ts",
  workers: 1,
  timeout: 120000,
  use: {
    baseURL: "http://127.0.0.1:4176",
    viewport: { width: 390, height: 844 },
    reducedMotion: "reduce",
    serviceWorkers: "block",
    launchOptions: {
      channel: process.env.PW_CHANNEL || "chromium",
      args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
    },
  },
  webServer: [
    {
      command: `"${process.env.TEST_PYTHON || "python"}" -m tests.mobile_server`,
      cwd: "../backend",
      url: "http://127.0.0.1:8873/health",
      reuseExistingServer: false,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 4176 --strictPort",
      url: "http://127.0.0.1:4176",
      env: {
        VITE_SUPABASE_URL: "http://127.0.0.1:4176",
        VITE_SUPABASE_ANON_KEY: "test-only",
        VITE_API_BASE: "http://127.0.0.1:8873",
        VITE_DEMO_MODE: "false",
      },
      reuseExistingServer: false,
    },
  ],
});
