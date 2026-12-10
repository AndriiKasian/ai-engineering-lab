import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter } from "react-router";
import { RouterProvider } from "react-router/dom";

import { safeReturnTo } from "@/features/auth";
import { AuthConfigError, readAuthConfig } from "@/shared/config";

import "./index.css";
import { AuthProvider } from "./AuthProvider";
import { ConfigurationErrorPage } from "./ConfigurationErrorPage";
import { routes } from "./routes";

const rootElement = document.getElementById("root");
if (rootElement === null) {
  throw new Error("Root element #root not found");
}
const root = createRoot(rootElement);

let authConfig;
try {
  authConfig = readAuthConfig();
} catch (error) {
  if (!(error instanceof AuthConfigError)) {
    throw error;
  }
  // Names of the variables only, never their values.
  console.error(error.message);
}

if (authConfig === undefined) {
  root.render(
    <StrictMode>
      <ConfigurationErrorPage />
    </StrictMode>,
  );
} else {
  // The authentication provider wraps the router (Architecture §6.2).
  const router = createBrowserRouter(routes);
  root.render(
    <StrictMode>
      <AuthProvider
        config={authConfig}
        onRedirectCallback={(appState) => {
          // Leaves the callback address (no `code` or `state` stays in the
          // history) for a validated internal destination only.
          void router.navigate(safeReturnTo(appState?.returnTo), {
            replace: true,
          });
        }}
      >
        <RouterProvider router={router} />
      </AuthProvider>
    </StrictMode>,
  );
}
