// Public Vite environment variables of this application (Task 2.4.1). Only
// variables prefixed with VITE_ reach the browser bundle; never put a secret
// in one. Unset variables are undefined.
interface ImportMetaEnv {
  readonly VITE_AUTH0_DOMAIN?: string;
  readonly VITE_AUTH0_CLIENT_ID?: string;
  readonly VITE_AUTH0_AUDIENCE?: string;
}
