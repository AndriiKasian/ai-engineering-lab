import { redirect, type RouteObject } from "react-router";

import { NotFoundPage } from "./NotFoundPage";
import { RootLayout } from "./RootLayout";
import { RouteErrorBoundary } from "./RouteErrorBoundary";
import { WorkspacePage } from "./WorkspacePage";

// Central route configuration (Task 1.4.2). Production passes it to
// createBrowserRouter (main.tsx); tests pass the same objects to
// createMemoryRouter. Further sections (/documents, /research, /evaluations)
// are added with their features.
export const routes: RouteObject[] = [
  {
    path: "/",
    Component: RootLayout,
    ErrorBoundary: RouteErrorBoundary,
    children: [
      { index: true, loader: () => redirect("/workspace") },
      { path: "workspace", Component: WorkspacePage },
      { path: "*", Component: NotFoundPage },
    ],
  },
];
