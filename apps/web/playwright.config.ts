import { defineConfig } from "@playwright/test";

const python = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";

// Uses the installed Chrome. Set PW_CHANNEL=chromium after `npx playwright install chromium`.
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: 3,
  timeout: 40_000,
  expect: { timeout: 10_000 },
  reporter: "list",
  use: {
    baseURL: "http://localhost:3000",
    channel: process.env.PW_CHANNEL ?? "chrome",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `"${python}" -m vibe_audit.dev`,
      cwd: "../api",
      url: "http://127.0.0.1:8000/api/v1/health",
      reuseExistingServer: true,
    },
    { command: "npm run dev", url: "http://localhost:3000", reuseExistingServer: true },
  ],
});
