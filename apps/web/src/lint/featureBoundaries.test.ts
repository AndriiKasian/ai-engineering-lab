// Regression controls for the "feature-boundaries" ESLint rule (Task 3.9.1).
// They run the rule against virtual files (no feature directory is needed), so
// they also cover features that do not exist yet, at any directory depth.

import { RuleTester } from "eslint";
import tseslint from "typescript-eslint";
import { describe, expect, it } from "vitest";

import {
  featureBoundaries,
  fileSegments,
  targetSegments,
  violation,
} from "./featureBoundaries";

RuleTester.describe = describe;
RuleTester.it = it;
RuleTester.itOnly = it.only;

const ROOT = "/virtual/project/src";
const options = [{ srcRoot: ROOT }];
const at = (path: string): string => `${ROOT}/${path}`;

const tester = new RuleTester({
  languageOptions: {
    parser: tseslint.parser,
    ecmaVersion: 2023,
    sourceType: "module",
  },
});

const app = (code: string) => ({
  code,
  filename: at("app/routes.ts"),
  options,
});
const feature = (path: string, code: string) => ({
  code,
  filename: at(path),
  options,
});

tester.run("feature-boundaries", featureBoundaries, {
  valid: [
    // Public entry points, by alias and by relative path, from anywhere.
    app('import { RequireAuth } from "@/features/auth";'),
    app('import { RequireAuth } from "@/features/auth/index";'),
    app('import { RequireAuth } from "@/features/auth/index.ts";'),
    app('import type { AuthAction } from "../features/auth";'),
    app('export { RequireAuth } from "@/features/auth";'),
    app('export * from "@/features/auth";'),
    app('const load = () => import("@/features/auth");'),
    app('import "./../features/auth/../auth";'),
    feature("features/workspace/Chat.tsx", 'import "@/features/auth";'),
    feature(
      "features/workspace/a/b/c/d/e/Deep.ts",
      'import "@/features/auth";',
    ),
    // Inside one feature: any path within it, at any depth, alias or relative.
    feature("features/auth/a.ts", 'import { b } from "./b";'),
    feature("features/auth/a.ts", 'import { b } from "./sub/deep/b";'),
    feature("features/auth/sub/a.ts", 'import { b } from "../b";'),
    feature("features/auth/sub/a.ts", 'import { b } from "../returnTo";'),
    feature(
      "features/auth/a/b/c/d/e/f.ts",
      'import "../../../../../returnTo";',
    ),
    feature(
      "features/auth/a/b/c/d/e/f.ts",
      'import "../../x/../../../../returnTo";',
    ),
    feature(
      "features/auth/a.ts",
      'import { b } from "@/features/auth/returnTo";',
    ),
    feature("features/auth/a.ts", 'export { b } from "./returnTo";'),
    feature(
      "features/auth/a.ts",
      'import type { T } from "./authActionsContext";',
    ),
    feature("features/auth/a.ts", 'import("./lazy");'),
    // Other layers and packages are not this rule's business.
    feature("features/auth/a.ts", 'import { x } from "@/shared/config";'),
    feature("features/auth/a.ts", 'import { x } from "react";'),
    feature("features/auth/a.ts", 'import { x } from "@aiel/api-contract";'),
    app('import { x } from "./AppShell";'),
    app('import { x } from "../shared/api";'),
    // A feature directory named like a layer elsewhere is not the layer.
    feature("features/auth/a.ts", 'import "./app/thing";'),
    feature("features/auth/app/a.ts", 'import "../b";'),
    // Non-literal dynamic imports and files outside src are not examined.
    feature("features/auth/a.ts", "import(name);"),
    { code: 'import "@/app/routes";', filename: "/elsewhere/x.ts", options },
    feature("features/auth/a.ts", 'import "@/features/auth";'),
  ],
  invalid: [
    // features must not import app (alias, relative, normalized, any depth).
    ...[
      'import { routes } from "@/app/routes";',
      'import { routes } from "@/app";',
      'import type { R } from "@/app/routes";',
      'export { routes } from "@/app/routes";',
      'export * from "@/app/routes";',
      'const load = () => import("@/app/routes");',
      "const load = () => import(`@/app/routes`);",
      'import { routes } from "../../app/routes";',
      'import { routes } from "../../x/../app/routes";',
      'import { routes } from "./../../app/./routes";',
    ].map((code) => ({
      ...feature("features/auth/a.ts", code),
      errors: [{ messageId: "featureImportsApp" as const }],
    })),
    {
      ...feature(
        "features/auth/a/b/c/d/e/f.ts",
        'import "../../../../../../../app/routes";',
      ),
      errors: [{ messageId: "featureImportsApp" }],
    },
    {
      ...feature("features/workspace/Chat.tsx", 'import "@/app/routes";'),
      errors: [{ messageId: "featureImportsApp" }],
    },
    {
      ...feature("features/auth/sub/a.ts", 'import "../../../app/routes";'),
      errors: [{ messageId: "featureImportsApp" }],
    },
    // Deep imports into a feature from outside it.
    ...[
      'import { x } from "@/features/auth/returnTo";',
      'import type { A } from "@/features/auth/authActionsContext";',
      'export { x } from "@/features/auth/returnTo";',
      'export * from "@/features/auth/returnTo";',
      'const load = () => import("@/features/auth/returnTo");',
      'import { x } from "../features/auth/returnTo";',
      'import { x } from "./../features/auth/./returnTo";',
      'import { x } from "../features/auth/sub/deep/x";',
      'import { x } from "../features/auth/../auth/returnTo";',
      'import { x } from "../shared/../features/auth/returnTo";',
      'import { x } from "@/features/auth/index.css";',
    ].map((code) => ({
      ...app(code),
      errors: [{ messageId: "featureDeepImport" as const }],
    })),
    // Between features, at any depth of the importing file.
    ...[
      ["features/workspace/Chat.tsx", 'import "@/features/auth/returnTo";'],
      ["features/workspace/Chat.tsx", 'import "../auth/returnTo";'],
      ["features/workspace/Chat.tsx", 'import "./../auth/./returnTo";'],
      [
        "features/workspace/Chat.tsx",
        'import "../workspace/../auth/returnTo";',
      ],
      ["features/workspace/a/Chat.tsx", 'import "../../auth/returnTo";'],
      ["features/workspace/a/b/Chat.tsx", 'import "../../../auth/returnTo";'],
      [
        "features/workspace/a/b/c/Chat.tsx",
        'import "../../../../auth/returnTo";',
      ],
      [
        "features/workspace/a/b/c/d/e/Chat.tsx",
        'import "../../../../../../auth/x/y";',
      ],
      [
        "features/workspace/a/b/c/d/e/Chat.tsx",
        'import "../../../../../../features/auth/x";',
      ],
      ["features/auth/a.ts", 'import "../workspace/internal";'],
      ["features/auth/sub/a.ts", 'import "../../workspace/internal";'],
      [
        "features/auth/sub/a.ts",
        'import type { T } from "../../workspace/internal";',
      ],
      ["features/auth/sub/a.ts", 'export * from "../../workspace/internal";'],
      [
        "features/auth/a.ts",
        'const x: import("@/features/workspace/internal").T = 1;',
      ],
    ].map(([path, code]) => ({
      ...feature(path ?? "", code ?? ""),
      errors: [{ messageId: "featureDeepImport" as const }],
    })),
    // Each violation is reported once.
    {
      ...feature(
        "features/auth/a.ts",
        'import "@/app/routes";\nimport "@/features/workspace/x";',
      ),
      errors: [
        { messageId: "featureImportsApp", line: 1 },
        { messageId: "featureDeepImport", line: 2 },
      ],
    },
  ],
});

describe("path normalization", () => {
  it("resolves the alias and relative specifiers below src", () => {
    expect(targetSegments("@/features/auth", [])).toEqual(["features", "auth"]);
    expect(targetSegments("./b", ["features", "auth"])).toEqual([
      "features",
      "auth",
      "b",
    ]);
    expect(targetSegments("../x/./../y", ["features", "auth"])).toEqual([
      "features",
      "y",
    ]);
    expect(targetSegments("react", ["app"])).toBeNull();
    expect(targetSegments("../../../x", ["features", "auth"])).toBeNull();
  });

  it("locates the importing file below src, with either separator", () => {
    expect(fileSegments("/p/src/features/auth/a.ts", "/p/src")).toEqual([
      "features",
      "auth",
      "a.ts",
    ]);
    expect(fileSegments("C:\\p\\src\\app\\a.ts", "C:\\p\\src\\")).toEqual([
      "app",
      "a.ts",
    ]);
    expect(fileSegments("/p/srcx/app/a.ts", "/p/src")).toBeNull();
  });

  it("names the broken boundary", () => {
    expect(violation(["features", "auth", "a.ts"], ["app", "routes"])).toBe(
      "featureImportsApp",
    );
    expect(violation(["app", "a.ts"], ["features", "auth", "x"])).toBe(
      "featureDeepImport",
    );
    expect(
      violation(["app", "a.ts"], ["features", "auth", "index.ts"]),
    ).toBeNull();
    expect(
      violation(["features", "auth", "a.ts"], ["features", "auth", "x"]),
    ).toBeNull();
    expect(violation(["app", "a.ts"], ["features"])).toBeNull();
  });
});
