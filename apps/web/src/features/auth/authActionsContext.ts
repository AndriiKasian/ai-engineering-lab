import { createContext, useContext } from "react";

export type AuthAction = "sign-in" | "sign-out";

/** Sign-in and sign-out actions shared by every control on the page. */
export interface AuthActions {
  /** The action in progress; while set, no other action can start. */
  readonly pending: AuthAction | null;
  /** The last action that failed before leaving the page. */
  readonly failed: AuthAction | null;
  readonly signIn: (returnTo: string) => void;
  readonly signOut: () => void;
}

export const AuthActionsContext = createContext<AuthActions | null>(null);

export function useAuthActions(): AuthActions {
  const actions = useContext(AuthActionsContext);
  if (actions === null) {
    throw new Error("useAuthActions must be used inside AuthActionsProvider");
  }
  return actions;
}
