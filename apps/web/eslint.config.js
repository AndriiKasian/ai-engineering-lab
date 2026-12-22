import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import { defineConfig, globalIgnores } from "eslint/config";
import { resolve } from "node:path";
import globals from "globals";
import tseslint from "typescript-eslint";

import { featureBoundaries } from "./src/lint/featureBoundaries.ts";

// Architecture enforcement (Task 1.6.1; Architecture §5.2 and §5.4,
// Engineering Standards §2.2). Rules match import specifiers: "@/..." aliases
// and relative paths. They do not resolve paths, so a relative pattern also
// matches a same-named directory at another depth (none exists). ESLint
// replaces rule options instead of merging them, so each file group below
// receives its complete option set and the groups never overlap.

const CONTRACT = "@aiel/api-contract";

// Allowed everywhere in src: the contract's public entry point, as types only.
const contractPath = {
  name: CONTRACT,
  allowTypeImports: true,
  message: `${CONTRACT} has no runtime code: use \`import type\`.`,
};

const restrictedEverywhere = [
  {
    regex: "^@aiel/api-contract/|(^|/)packages/api-contract(/|$)",
    message: `Import the generated contract only through its public entry point "${CONTRACT}".`,
  },
  {
    regex: "^@/shared/api/|^(\\.\\./)+(shared/)?api/",
    message:
      'Import the API layer only through its public interface "@/shared/api".',
  },
];

const restrictedInShared = [
  {
    regex: "^@/(app|features)(/|$)|^(\\.\\./)+(app|features)(/|$)",
    message: "shared must not depend on app or features (Architecture §5.2).",
  },
];

const openapiFetchPath = {
  name: "openapi-fetch",
  message: 'Use the typed client from "@/shared/api" (Architecture §5.4).',
};

const networkGlobals = [
  "fetch",
  "XMLHttpRequest",
  "EventSource",
  "WebSocket",
].map((name) => ({
  name,
  message:
    'Network access goes only through "@/shared/api" (Engineering Standards §2.2).',
}));
const networkProperties = ["window", "globalThis", "self"].map((object) => ({
  object,
  property: "fetch",
  message:
    'Network access goes only through "@/shared/api" (Engineering Standards §2.2).',
}));

function architectureRules({ shared, apiLayer }) {
  return {
    "@typescript-eslint/no-restricted-imports": [
      "error",
      {
        paths: apiLayer ? [contractPath] : [contractPath, openapiFetchPath],
        patterns: shared
          ? [...restrictedEverywhere, ...restrictedInShared]
          : restrictedEverywhere,
      },
    ],
    ...(apiLayer
      ? {}
      : {
          "no-restricted-globals": ["error", ...networkGlobals],
          "no-restricted-properties": ["error", ...networkProperties],
        }),
  };
}

export default defineConfig([
  globalIgnores(["dist", ".e2e"]),
  {
    files: ["**/*.{ts,tsx}"],
    extends: [
      js.configs.recommended,
      tseslint.configs.strictTypeChecked,
      tseslint.configs.stylisticTypeChecked,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2023,
      globals: globals.browser,
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
  },
  {
    name: "architecture/app",
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/shared/**"],
    rules: architectureRules({ shared: false, apiLayer: false }),
  },
  // Feature boundaries (Block 3.9, Task 3.9.1; Architecture §5.2): a path-aware
  // rule, independent of directory depth, for every `src/features/<name>`.
  {
    name: "architecture/features",
    files: ["src/**/*.{ts,tsx}"],
    plugins: {
      architecture: { rules: { "feature-boundaries": featureBoundaries } },
    },
    rules: {
      "architecture/feature-boundaries": [
        "error",
        { srcRoot: resolve(import.meta.dirname, "src") },
      ],
    },
  },
  {
    name: "architecture/shared",
    files: ["src/shared/**/*.{ts,tsx}"],
    ignores: ["src/shared/api/**"],
    rules: architectureRules({ shared: true, apiLayer: false }),
  },
  {
    name: "architecture/shared-api",
    files: ["src/shared/api/**/*.{ts,tsx}"],
    rules: architectureRules({ shared: true, apiLayer: true }),
  },
  {
    files: ["**/*.js"],
    extends: [js.configs.recommended],
    languageOptions: { globals: globals.node },
  },
]);
