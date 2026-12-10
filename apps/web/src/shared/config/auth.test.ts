import { afterEach, describe, expect, it, vi } from "vitest";

import {
  AUTH_ENV,
  AuthConfigError,
  parseAuthConfig,
  readAuthConfig,
  type AuthEnvironment,
} from "@/shared/config";

const VALID = {
  VITE_AUTH0_DOMAIN: "aiel-test-tenant.eu.auth0.example",
  VITE_AUTH0_CLIENT_ID: "SyntheticSpaClient0001",
  VITE_AUTH0_AUDIENCE: "https://api.ai-engineering-lab.example",
} as const satisfies AuthEnvironment;

function invalidVariables(environment: AuthEnvironment): readonly string[] {
  try {
    parseAuthConfig(environment);
  } catch (error) {
    if (error instanceof AuthConfigError) {
      return error.variables;
    }
    throw error;
  }
  return [];
}

describe("parseAuthConfig", () => {
  it("returns the validated configuration", () => {
    expect(parseAuthConfig(VALID)).toEqual({
      domain: VALID.VITE_AUTH0_DOMAIN,
      clientId: VALID.VITE_AUTH0_CLIENT_ID,
      audience: VALID.VITE_AUTH0_AUDIENCE,
    });
  });

  it("names exactly the three public variables", () => {
    expect(Object.values(AUTH_ENV)).toEqual([
      "VITE_AUTH0_DOMAIN",
      "VITE_AUTH0_CLIENT_ID",
      "VITE_AUTH0_AUDIENCE",
    ]);
  });

  it("reports every missing variable", () => {
    expect(invalidVariables({})).toEqual(Object.values(AUTH_ENV));
  });

  it.each(Object.values(AUTH_ENV))("requires %s", (name) => {
    expect(invalidVariables({ ...VALID, [name]: undefined })).toEqual([name]);
    expect(invalidVariables({ ...VALID, [name]: "" })).toEqual([name]);
  });

  it.each([
    "https://aiel-test-tenant.eu.auth0.example",
    "aiel-test-tenant.eu.auth0.example/",
    "aiel-test-tenant.eu.auth0.example:443",
    "aiel-test-tenant.eu.auth0.example/path",
    "user@aiel-test-tenant.eu.auth0.example",
    "AIEL-test-tenant.eu.auth0.example",
    " aiel-test-tenant.eu.auth0.example",
    "localhost",
    "192.168.0.1",
    "-tenant.auth0.example",
    "tenant-.auth0.example",
    "tenant..auth0.example",
    `${"a".repeat(64)}.auth0.example`,
    // 263 characters: longer than a DNS name may be (253).
    `${"a".repeat(63)}.${"b".repeat(63)}.${"c".repeat(63)}.${"d".repeat(63)}.example`,
  ])("rejects the domain %j", (domain) => {
    expect(invalidVariables({ ...VALID, VITE_AUTH0_DOMAIN: domain })).toEqual([
      "VITE_AUTH0_DOMAIN",
    ]);
  });

  it.each(["client id", "client/id", "client+id", "x".repeat(129)])(
    "rejects the client ID %j",
    (clientId) => {
      expect(
        invalidVariables({ ...VALID, VITE_AUTH0_CLIENT_ID: clientId }),
      ).toEqual(["VITE_AUTH0_CLIENT_ID"]);
    },
  );

  it.each(["https://api example", "https://api\tx", "apié", "a".repeat(256)])(
    "rejects the audience %j",
    (audience) => {
      expect(
        invalidVariables({ ...VALID, VITE_AUTH0_AUDIENCE: audience }),
      ).toEqual(["VITE_AUTH0_AUDIENCE"]);
    },
  );

  it("accepts the boundary lengths the backend accepts", () => {
    expect(
      parseAuthConfig({
        ...VALID,
        VITE_AUTH0_CLIENT_ID: "x".repeat(128),
        VITE_AUTH0_AUDIENCE: "a".repeat(255),
      }).clientId,
    ).toHaveLength(128);
  });

  it("rejects values that are not strings", () => {
    expect(invalidVariables({ ...VALID, VITE_AUTH0_CLIENT_ID: 42 })).toEqual([
      "VITE_AUTH0_CLIENT_ID",
    ]);
  });

  it("never repeats configuration values in the error", () => {
    const marker = "Synthetic-Marker-91c2";
    const environment = {
      VITE_AUTH0_DOMAIN: `${marker}.example/`,
      VITE_AUTH0_CLIENT_ID: `${marker} x`,
      VITE_AUTH0_AUDIENCE: `${marker} y`,
    };

    expect(() => parseAuthConfig(environment)).toThrow(
      new AuthConfigError(Object.values(AUTH_ENV)),
    );
    try {
      parseAuthConfig(environment);
    } catch (error) {
      expect(String(error)).not.toContain(marker);
      expect(String(error)).toBe(
        "AuthConfigError: Authentication is not configured: missing or invalid " +
          "VITE_AUTH0_DOMAIN, VITE_AUTH0_CLIENT_ID, VITE_AUTH0_AUDIENCE",
      );
    }
  });
});

describe("readAuthConfig", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("reads the build's Vite variables", () => {
    for (const [name, value] of Object.entries(VALID)) {
      vi.stubEnv(name, value);
    }

    expect(readAuthConfig()).toEqual(parseAuthConfig(VALID));
  });

  it("fails when the build is not configured", () => {
    for (const name of Object.values(AUTH_ENV)) {
      vi.stubEnv(name, "");
    }

    expect(() => readAuthConfig()).toThrow(AuthConfigError);
  });
});
