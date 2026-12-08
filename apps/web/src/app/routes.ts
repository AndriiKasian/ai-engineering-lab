import { redirect, type RouteObject } from "react-router";

import { AppShell } from "./AppShell";
import { NotFoundPage } from "./NotFoundPage";
import { RootErrorBoundary } from "./RootErrorBoundary";
import { RouteErrorBoundary } from "./RouteErrorBoundary";
import { WorkspacePage } from "./WorkspacePage";

// Central route configuration. Production passes it to createBrowserRouter
// (main.tsx); tests pass the same objects to createMemoryRouter. Further
// sections (/documents, /research, /evaluations) are added with their features.
//
// Two error boundaries: the top-level route's boundary handles failures of the
// shell itself and renders without it; the pathless content route's boundary
// handles errors of route content inside the shell (its Outlet).
export const routes: RouteObject[] = [
  {
    id: "root",
    path: "/",
    Component: AppShell,
    ErrorBoundary: RootErrorBoundary,
    children: [
      {
        id: "content",
        ErrorBoundary: RouteErrorBoundary,
        children: [
          { index: true, loader: () => redirect("/workspace") },
          { path: "workspace", Component: WorkspacePage },
          { path: "*", Component: NotFoundPage },
        ],
      },
    ],
  },
];
