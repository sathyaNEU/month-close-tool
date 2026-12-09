// The browser suite (Stage 9a, gate 9a): Playwright against the local stack, with axe on every page. It runs inside
// the official Playwright image (make ui-e2e), on the stack's network, so Chromium, Firefox and WebKit are the same
// everywhere: every test in Chromium, the @smoke ones in Firefox and WebKit too.
import { defineConfig, devices } from "@playwright/test";

const env = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env ?? {};

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  workers: 2,
  retries: 0,
  forbidOnly: true,
  reporter: [["list"], ["json", { outputFile: "test-results/results.json" }]],
  use: {
    baseURL: env.CLOSE_UI_URL ?? "http://127.0.0.1:8088",
    trace: "off",
    screenshot: "only-on-failure",
    locale: "en-US",
    timezoneId: "UTC",
    reducedMotion: "reduce", // Carbon skips its transitions, so axe measures settled colours
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "firefox", use: { ...devices["Desktop Firefox"] }, grep: /@smoke/ },
    { name: "webkit", use: { ...devices["Desktop Safari"] }, grep: /@smoke/ },
  ],
});
