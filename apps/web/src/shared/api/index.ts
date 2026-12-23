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
export {
  cancelRun,
  getRunStatus,
  submitRun,
  type ChatErrorInfo,
  type RunCancelResult,
  type RunCancelView,
  type RunCreateRequest,
  type RunSelection,
  type RunStatusResult,
  type RunState,
  type SubmitResult,
} from "./chatRuns";
export {
  isTerminalEvent,
  RunStreamError,
  type RunEvent,
  type RunStreamErrorCode,
} from "./sse";
