// Public interface of the shared API layer (Task 1.5.3). Import from
// "@/shared/api", never from its internal modules.
export {
  createApiClient,
  defaultApiBaseUrl,
  type ApiClient,
  type ApiClientOptions,
  type ApiFetch,
} from "./client";
