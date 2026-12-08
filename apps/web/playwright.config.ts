import { defineConfig, devices } from "@playwright/test";

// Browser smoke tests (Task 1.6.2) against the production build of this app,
// served by a test-owned `vite preview` on a dedicated port. Run from apps/web:
// `corepack pnpm run test:e2e` (Chromium installed once with
// `corepack pnpm exec playwright install chromium`).
//
// Everything Playwright writes stays under the git-ignored `.e2e/` directory:
// the build it serves, per-test artifacts and the HTML report.

// Dedicated port, refused if taken (`--strictPort`), and never reused: a
// developer's own `vite` or `vite preview` server is never tested by mistake.
const PORT = 4783;
const BASE_URL = `http://127.0.0.1:${PORT.toString()}`;

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./.e2e/results",
  fullyParallel: true,
  // `test.only` fails the run instead of silently skipping the other tests.
  forbidOnly: true,
  retries: 0,
  // Bounded: per test, per assertion, per action and navigation, whole run.
  timeout: 15_000,
  expect: { timeout: 5_000 },
  globalTimeout: 300_000,
  reporter: [
    ["list"],
    ["html", { outputFolder: "./.e2e/report", open: "never" }],
  ],
  use: {
    baseURL: BASE_URL,
    actionTimeout: 5_000,
    navigationTimeout: 10_000,
    // Failure diagnostics only. The app has no credentials or secrets to leak;
    // traces and screenshots still stay local (git-ignored).
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [
    {
      name: "chromium",
      // Real Chromium (new headless mode), not the headless shell.
      use: { ...devices["Desktop Chrome"], channel: "chromium" },
    },
  ],
  webServer: {
    command:
      "corepack pnpm exec vite build --outDir .e2e/dist --emptyOutDir && " +
      `corepack pnpm exec vite preview --outDir .e2e/dist --host 127.0.0.1 --port ${PORT.toString()} --strictPort`,
    url: BASE_URL,
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: "ignore",
    stderr: "pipe",
    gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 },
  },
});
