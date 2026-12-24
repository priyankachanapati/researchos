import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against the running app (frontend on :3000, API on :8000).
 * Sign-in uses Clerk testing tokens for the development instance; keys are read from .env.local by
 * the global setup and never printed. Runs locally: `npm run e2e`.
 */
export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global.setup.ts",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
