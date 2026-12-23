import { redirect, type RouteObject } from "react-router";

import { RequireAuth } from "@/features/auth";
import { WorkspacePage } from "@/features/workspace";

import { AppShell } from "./AppShell";
import { NotFoundPage } from "./NotFoundPage";
import { RootErrorBoundary } from "./RootErrorBoundary";
import { RouteErrorBoundary } from "./RouteErrorBoundary";

// Central route configuration. Production passes it to createBrowserRouter
// (main.tsx); tests pass the same objects to createMemoryRouter. Further
// sections (/documents, /research, /evaluations) are added with their features.
//
// Two error boundaries: the top-level route's boundary handles failures of the
// shell itself and renders without it; the pathless content route's boundary
// handles errors of route content inside the shell (its Outlet).
//
// The private Workspace is wrapped in RequireAuth (Task 2.4.2), a pathless
// layout route that renders it only for an authenticated session; Not Found
// stays public. The index redirect keeps the query, because Auth0 returns to
// the application's origin with the authorization response (`code`, `state`)
// in it, and the SDK reads it from the address after the redirect.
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
          {
            index: true,
            loader: ({ request }) =>
              redirect(`/workspace${new URL(request.url).search}`),
          },
          {
            Component: RequireAuth,
            children: [
              // The selected conversation is part of the address (Task 3.9.2).
              { path: "workspace/:conversationId?", Component: WorkspacePage },
            ],
          },
          { path: "*", Component: NotFoundPage },
        ],
      },
    ],
  },
];
