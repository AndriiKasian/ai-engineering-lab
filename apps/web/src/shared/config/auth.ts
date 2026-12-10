/**
 * Auth0 configuration of the single-page application (Task 2.4.1, ADR-0008).
 *
 * Three public values, read from Vite environment variables at build time
 * (`apps/web/.env.local` locally; see `apps/web/.env.example`):
 *
 * - `VITE_AUTH0_DOMAIN`: the tenant's host name. `https://<domain>/` must equal
 *   the backend's `AIEL_AUTH_ISSUER`.
 * - `VITE_AUTH0_CLIENT_ID`: the SPA's client ID, equal to `AIEL_AUTH_CLIENT_ID`.
 * - `VITE_AUTH0_AUDIENCE`: the API identifier, equal to `AIEL_AUTH_AUDIENCE`.
 *
 * The rules mirror the backend's validation (`app/config/settings.py`), so a
 * value the API would reject is rejected here too. None of these values is a
 * secret; a single-page application never holds a client secret. Errors name
 * the invalid variables only and never repeat their values.
 */

/** Validated Auth0 configuration. */
export interface AuthConfig {
  /** Tenant host name, for example `example.eu.auth0.com` (no scheme). */
  readonly domain: string;
  readonly clientId: string;
  readonly audience: string;
}

/** Names of the environment variables that configure authentication. */
export const AUTH_ENV = {
  domain: "VITE_AUTH0_DOMAIN",
  clientId: "VITE_AUTH0_CLIENT_ID",
  audience: "VITE_AUTH0_AUDIENCE",
} as const satisfies Record<keyof AuthConfig, string>;

export type AuthEnvName = (typeof AUTH_ENV)[keyof AuthConfig];

/** Raw values as Vite provides them; unset variables are `undefined`. */
export type AuthEnvironment = Readonly<Partial<Record<AuthEnvName, unknown>>>;

/** Missing or invalid configuration. The message lists variable names only. */
export class AuthConfigError extends Error {
  override readonly name = "AuthConfigError";
  readonly variables: readonly AuthEnvName[];

  constructor(variables: readonly AuthEnvName[]) {
    super(
      `Authentication is not configured: missing or invalid ${variables.join(", ")}`,
    );
    this.variables = variables;
  }
}

// Lowercase DNS host name with at least one dot, labels of 1-63 characters;
// the same pattern as the backend's issuer host (`_AUTH_HOST_PATTERN`).
const HOST_LABEL = "[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?";
const HOST_PATTERN = new RegExp(`^${HOST_LABEL}(?:\\.${HOST_LABEL})+$`);
const CLIENT_ID_PATTERN = /^[A-Za-z0-9._-]{1,128}$/;
// 1-255 printable ASCII characters without whitespace.
const AUDIENCE_PATTERN = /^[\x21-\x7e]{1,255}$/;

function isDomain(value: string): boolean {
  const lastLabel = value.slice(value.lastIndexOf(".") + 1);
  return (
    value.length <= 253 && HOST_PATTERN.test(value) && !/^\d+$/.test(lastLabel)
  );
}

const RULES: Record<keyof AuthConfig, (value: string) => boolean> = {
  domain: isDomain,
  clientId: (value) => CLIENT_ID_PATTERN.test(value),
  audience: (value) => AUDIENCE_PATTERN.test(value),
};

/**
 * Validate the authentication configuration.
 *
 * @throws {AuthConfigError} naming every missing or invalid variable.
 */
export function parseAuthConfig(environment: AuthEnvironment): AuthConfig {
  const invalid: AuthEnvName[] = [];
  const valid: Partial<Record<keyof AuthConfig, string>> = {};
  for (const key of Object.keys(AUTH_ENV) as (keyof AuthConfig)[]) {
    const value = environment[AUTH_ENV[key]];
    if (typeof value === "string" && RULES[key](value)) {
      valid[key] = value;
    } else {
      invalid.push(AUTH_ENV[key]);
    }
  }
  const { domain, clientId, audience } = valid;
  if (
    invalid.length > 0 ||
    domain === undefined ||
    clientId === undefined ||
    audience === undefined
  ) {
    throw new AuthConfigError(invalid);
  }
  return { domain, clientId, audience };
}

/**
 * Read and validate the configuration of this build. Each variable is read
 * by its full name, so that Vite replaces it at build time.
 */
export function readAuthConfig(): AuthConfig {
  return parseAuthConfig({
    VITE_AUTH0_DOMAIN: import.meta.env.VITE_AUTH0_DOMAIN,
    VITE_AUTH0_CLIENT_ID: import.meta.env.VITE_AUTH0_CLIENT_ID,
    VITE_AUTH0_AUDIENCE: import.meta.env.VITE_AUTH0_AUDIENCE,
  });
}
