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
 * The provider is keyed by the cache's generation, so the whole tree below it is
 * mounted anew with each new cache; mounted observers (`useQuery`) therefore never keep
 * the previous identity's data, and component state below it is not carried
 * over to another identity either.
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
    generation: 0,
    client: createQueryClient(),
  }));
  let current = held;
  if (held.identity !== identity) {
    // A new identity gets a new cache during render (React's pattern for state
    // derived from a changed value), so no frame serves the previous one. The
    // one exception is arriving from "nobody" (the application starting, or a
    // sign-in completing): no query that needs an identity runs for nobody, so
    // the same cache is kept and the application is not remounted (which would
    // discard the shell's state in the middle of signing in).
    current =
      held.identity === NOBODY
        ? { ...held, identity }
        : {
            identity,
            generation: held.generation + 1,
            client: createQueryClient(),
          };
    setHeld(current);
  }
  const { client, generation } = current;

  useEffect(
    () => () => {
      void client.cancelQueries();
      client.clear();
    },
    [client],
  );

  // The key remounts everything below when a new cache is made: a query
  // observer binds to the client it was created with, so a new client alone
  // would leave mounted observers showing the previous identity's cache.
  return (
    <QueryClientProvider key={generation} client={client}>
      {children}
    </QueryClientProvider>
  );
}

const NOBODY = "none";

function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  });
}
