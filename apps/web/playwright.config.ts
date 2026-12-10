import { defineConfig, devices } from "@playwright/test";

// Browser tests, run from apps/web with `corepack pnpm run test:e2e` (Chromium
// installed once with `corepack pnpm exec playwright install chromium`):
// - smoke tests (Task 1.6.2) against the production build, served by a
//   test-owned `vite preview` on a dedicated port;
// - the browser-to-API test (Task 1.7.2): the real typed client, loaded by the
//   browser from a test-owned Vite development server, calls a test-owned
//   FastAPI through Vite's same-origin development proxy.
// Playwright starts all three servers before the tests and stops them after.
//
// Everything Playwright writes stays under the git-ignored `.e2e/` directory:
// the build it serves, per-test artifacts and the HTML report.

// Dedicated port, refused if taken (`--strictPort`), and never reused: a
// developer's own `vite` or `vite preview` server is never tested by mistake.
const PORT = 4783;
const BASE_URL = `http://127.0.0.1:${PORT.toString()}`;

// Vite development server for the browser-to-API test (also strict and never
// reused). It compiles the typed client from source on request; nothing of the
// test is part of the production build.
const DEV_PORT = 4784; // also used in e2e/api.spec.ts
const DEV_URL = `http://127.0.0.1:${DEV_PORT.toString()}`;

// FastAPI on the development proxy's fixed target (vite.config.ts). The port is
// refused if taken, for example by a developer's own API server: stop it first.
const API_URL = "http://127.0.0.1:8000";

// Every setting is given explicitly, so values in a developer's apps/api/.env
// never apply (environment variables take precedence over it). The file is still
// read: settings have no supported switch to skip it without a new mechanism.
// Broken lines or invalid values in it have no effect; only an unreadable or
// non-UTF-8 file stops this API, with a sanitized settings error (Task 1.7.2). Non-secret, synthetic
// database URLs point at closed port 1: GET /health never connects, and nothing
// can reach a real database.
const API_ENVIRONMENT = {
  AIEL_APP_NAME: "AI Engineering Lab API",
  AIEL_APP_VERSION: "0.1.0",
  AIEL_ENVIRONMENT: "test",
  AIEL_DEBUG: "false",
  AIEL_API_DOCS_ENABLED: "false",
  AIEL_DATABASE_URL:
    "postgresql+psycopg://aiel_app:not-a-secret@127.0.0.1:1/aiel_e2e",
  AIEL_MIGRATION_DATABASE_URL:
    "postgresql+psycopg://aiel_migrator:not-a-secret@127.0.0.1:1/aiel_e2e",
  // Synthetic, reserved-domain authentication settings (required at startup,
  // ADR-0008). No key set is fetched: GET /health is public and never
  // authenticates, so no identity provider is contacted.
  AIEL_AUTH_ISSUER: "https://aiel-e2e-tenant.auth.example/",
  AIEL_AUTH_AUDIENCE: "https://api.ai-engineering-lab.example",
  AIEL_AUTH_CLIENT_ID: "SyntheticE2eSpaClient",
};

// Synthetic, reserved-domain Auth0 configuration for the production build and
// the development server (Task 2.4.1). Explicit process variables take
// precedence over a developer's apps/web/.env.local, so the real tenant is never
// configured in these tests. Nothing is fetched from it: without a login the
// SDK contacts no tenant on page load.
const WEB_ENVIRONMENT = {
  VITE_AUTH0_DOMAIN: "aiel-e2e-tenant.auth.example",
  VITE_AUTH0_CLIENT_ID: "SyntheticE2eSpaClient",
  VITE_AUTH0_AUDIENCE: "https://api.ai-engineering-lab.example",
};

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
  webServer: [
    {
      command:
        "corepack pnpm exec vite build --outDir .e2e/dist --emptyOutDir && " +
        `corepack pnpm exec vite preview --outDir .e2e/dist --host 127.0.0.1 --port ${PORT.toString()} --strictPort`,
      env: WEB_ENVIRONMENT,
      url: BASE_URL,
      reuseExistingServer: false,
      timeout: 120_000,
      stdout: "ignore",
      stderr: "pipe",
      gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 },
    },
    {
      command: `corepack pnpm exec vite --host 127.0.0.1 --port ${DEV_PORT.toString()} --strictPort`,
      env: WEB_ENVIRONMENT,
      url: DEV_URL,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "ignore",
      stderr: "pipe",
      gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 },
    },
    {
      // The prepared, locked backend environment (`uv sync --locked`); no install.
      command:
        "uv run --locked --no-sync uvicorn --factory app.main_api:create_app --host 127.0.0.1 --port 8000",
      cwd: "../api",
      env: API_ENVIRONMENT,
      url: `${API_URL}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "ignore",
      stderr: "pipe",
      gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 },
    },
  ],
});
