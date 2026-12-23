import { createContext, useContext } from "react";

import type { ApiClient } from "@/shared/api";

/**
 * The public demo session as the interface sees it (Block 2.5). The token is
 * not part of it: it stays inside `DemoSessionProvider`.
 *
 * - `idle`: no demo session (also after every reload);
 * - `starting`: an explicit start is in progress;
 * - `active`: the API confirmed the session;
 * - `ended`: the session expired or the API rejected it; nothing restarts it;
 * - `failed`: the session could not be started.
 */
export type DemoSessionState =
  | { readonly status: "idle" }
  | { readonly status: "starting" }
  | { readonly status: "active"; readonly expiresAt: string }
  | { readonly status: "ended" }
  | { readonly status: "failed" };

export interface DemoSessionValue {
  readonly state: DemoSessionState;
  /** Start a demo session; ignored while one is starting or active. */
  readonly start: () => void;
  /** Discard the session locally (the server-side session is not revoked). */
  readonly end: () => void;
  /**
   * An API client that carries the demo session token (`Authorization: Demo`),
   * or `null` unless the session is `active`. The token itself stays inside the
   * provider and is read at the moment of each request, so ending the session
   * stops it at once.
   */
  readonly client: ApiClient | null;
}

export const DemoSessionContext = createContext<DemoSessionValue | null>(null);

export function useDemoSession(): DemoSessionValue {
  const value = useContext(DemoSessionContext);
  if (value === null) {
    throw new Error("useDemoSession must be used inside DemoSessionProvider");
  }
  return value;
}
