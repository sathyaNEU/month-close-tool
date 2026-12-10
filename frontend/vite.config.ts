// The UI's build (Stage 9a). `npm run build` writes dist/, which tools/build_dist.py puts into the app's wheel;
// `npm run dev` serves the UI with hot reload and sends /api and /__dev to the local stack's devproxy.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The local stack's devproxy (make up), or another API: CLOSE_UI_API=http://127.0.0.1:8899 npm run dev.
const ENV = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env ?? {};
const STACK = ENV.CLOSE_UI_API ?? "http://127.0.0.1:8088";
const PLEX = decodeURIComponent(new URL("./node_modules/@ibm/", import.meta.url).pathname);

export default defineConfig({
  plugins: [react()],
  resolve: {
    // Carbon's styles load the IBM Plex fonts from `~@ibm/plex`: bundled with the app, never from a CDN.
    alias: [{ find: /^~@ibm\//, replacement: PLEX }],
  },
  css: { preprocessorOptions: { scss: { quietDeps: true } } },
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api": STACK, "/__dev": STACK },
  },
  build: {
    target: ["chrome114", "edge114", "firefox135", "safari18.4"], // decision 8: what every supported browser runs
    outDir: "dist",
    assetsDir: "assets",
    sourcemap: false,
    manifest: true, // scripts/check-budget.mjs reads it
    reportCompressedSize: false,
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
    css: false,
  },
});
