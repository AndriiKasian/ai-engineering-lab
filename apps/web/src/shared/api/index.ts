// Public interface of the shared API layer (Task 1.5.3). Import from
// "@/shared/api", never from its internal modules.
export {
  AccessTokenError,
  createApiClient,
  createAuthenticatedApiClient,
  defaultApiBaseUrl,
  UnexpectedDestinationError,
  type AccessTokenProvider,
  type ApiClient,
  type ApiClientOptions,
  type ApiFetch,
  type AuthenticatedApiClientOptions,
} from "./client";
