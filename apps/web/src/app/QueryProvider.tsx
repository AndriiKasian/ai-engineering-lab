import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";

import { useSessionIdentity } from "@/features/auth";

/**
 * Server-state cache of the application (Task 3.9.2 prerequisite; TanStack
 * Query, Architecture §5.4).
 *
 * **One cache per identity, never shared.** The provider creates a new
 * `QueryClient` whenever the session identity changes (sign-in, sign-out, a
 * different user, the end or start of a demo session) and discards the previous
 * one at once: its queries are cancelled and its cache is cleared, so nothing
 * fetched for one identity can be displayed for another, and a response that
 * arrives late for the old identity lands in a cache nobody reads. The identity
 * is the authentication feature's own (`useSessionIdentity`); no token is
 * involved. The cache lives in memory only: nothing is persisted.
 *
 * Defaults: no automatic retry (every failure is shown as an explicit error
 * state, never retried silently) and no refetch on window focus (a fetch is an
 * explicit act); queries are stale at once, so data is re-read whenever a view
 * mounts. Features own their query keys and functions.
 */
export function QueryProvider({ children }: { children: ReactNode }) {
  const identity = useSessionIdentity();
  const [held, setHeld] = useState(() => ({
    identity,
    client: createQueryClient(),
  }));
  let current = held;
  if (held.identity !== identity) {
    // A new identity gets a new cache during render (React's pattern for state
    // derived from a changed value), so no frame serves the previous one.
    current = { identity, client: createQueryClient() };
    setHeld(current);
  }
  const { client } = current;

  useEffect(
    () => () => {
      void client.cancelQueries();
      client.clear();
    },
    [client],
  );

  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  });
}
