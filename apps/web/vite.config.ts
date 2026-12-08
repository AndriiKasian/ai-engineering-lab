import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Local backend for development only: the default address of
// `uv run --locked uvicorn --factory app.main_api:create_app` (README).
const DEV_API_TARGET = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    // Resolves the "@/*" alias from the TypeScript configuration (no
    // duplicated alias table and no Node.js path APIs).
    tsconfigPaths: true,
  },
  server: {
    // Development proxy (Task 1.5.3): the browser calls the API on its own
    // origin, and only the backend's real API paths are forwarded, unchanged,
    // to the one fixed local target: exactly `/health` (with an optional
    // query) and everything under `/api/v1/`. No path rewriting, so URLs match
    // the generated contract. Everything else stays with Vite. `vite preview`
    // inherits this proxy. The production build contains no proxy: production
    // hosting must route the same paths to the API (Stage 10).
    proxy: {
      "^/health(?:\\?.*)?$": { target: DEV_API_TARGET },
      "^/api/v1/": { target: DEV_API_TARGET },
    },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./vitest.setup.ts"],
    restoreMocks: true,
  },
});
