// Public interface of the authentication feature (Task 2.4.2). Other layers
// import only from "@/features/auth".
export { AccountControl } from "./AccountControl";
export { AuthActionsProvider } from "./authActions";
export { CurrentUserProvider } from "./currentUser";
export { DemoSessionProvider } from "./demoSession";
export { RequireAuth } from "./RequireAuth";
export { DEFAULT_RETURN_TO, safeReturnTo } from "./returnTo";
export { useSessionIdentity } from "./sessionIdentity";
export { useAuthorizedClient } from "./authorizedClient";
