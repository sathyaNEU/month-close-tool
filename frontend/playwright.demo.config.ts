// The browser suite as a walkthrough of the app's features (make ui-demo): each test recorded as a video at a readable
// pace, with a screenshot of where it ends. Chromium only, one test at a time, against the same stack as make ui-e2e.
import { defineConfig, devices } from "@playwright/test";

import base from "./playwright.config";

const viewport = { width: 1280, height: 800 };

export default defineConfig({
  ...base,
  timeout: 300_000, // the slowed actions add up
  workers: 1,
  retries: 0,
  outputDir: "demo-results",
  reporter: [["list"]],
  use: {
    ...base.use,
    viewport,
    video: { mode: "on", size: viewport },
    screenshot: "on",
    launchOptions: { slowMo: 350 }, // each action waits a moment, so a viewer can follow it
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport } }],
});
