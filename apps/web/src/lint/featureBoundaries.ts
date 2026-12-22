// ESLint rule "feature-boundaries" (Task 3.9.1; Architecture §5.2). Used by
// eslint.config.js only; nothing in the application imports it.
//
// It checks every static import, type import, re-export (`export … from`,
// `export * from`) and dynamic `import("…")` or `import("…")` type whose
// specifier is a string literal, for files under `srcRoot`:
//
// - a file in `features/<name>` must not import `app`;
// - a feature is reached from outside it only through its public entry point
//   (`features/<name>` or `features/<name>/index`); within `features/<name>`
//   any path inside the same feature is allowed.
//
// Path-aware, independent of directory depth: the "@/" alias is resolved to
// `srcRoot` and relative specifiers are resolved against the importing file,
// with "." and ".." segments normalized, before the boundaries are checked. It
// is not a module resolver: extensions and index files are matched by name
// only, symbolic links and other aliases are not followed, and non-literal
// dynamic imports, `require` and module-name strings (`vi.mock`) are not seen.
// The file is plain erasable TypeScript so that Node.js can load it from the
// ESLint configuration.

import type { Rule } from "eslint";

export interface FeatureBoundariesOptions {
  /** Absolute path of the application's `src` directory. */
  srcRoot: string;
}

const ALIAS = "@/";
const ENTRY = /^index(\.[cm]?[jt]sx?)?$/;

const toPosix = (path: string): string => path.replaceAll("\\", "/");

/** Segments of `parts` resolved from `base`; null if the path leaves `src`. */
function resolveSegments(base: string[], parts: string[]): string[] | null {
  const result = [...base];
  for (const part of parts) {
    if (part === "" || part === ".") continue;
    if (part === "..") {
      if (result.pop() === undefined) return null;
    } else {
      result.push(part);
    }
  }
  return result;
}

/** The segments below `src` that `specifier` names, or null if not applicable. */
export function targetSegments(
  specifier: string,
  importerDirectory: string[],
): string[] | null {
  if (specifier.startsWith(ALIAS)) {
    return resolveSegments(
      [],
      toPosix(specifier).slice(ALIAS.length).split("/"),
    );
  }
  if (
    specifier.startsWith("./") ||
    specifier.startsWith("../") ||
    specifier === "." ||
    specifier === ".."
  ) {
    return resolveSegments(importerDirectory, toPosix(specifier).split("/"));
  }
  return null;
}

/** The importing file's segments below `src`, or null if it is not under it. */
export function fileSegments(
  filename: string,
  srcRoot: string,
): string[] | null {
  const root = toPosix(srcRoot).replace(/\/+$/, "");
  const file = toPosix(filename);
  if (!file.startsWith(`${root}/`)) return null;
  return file
    .slice(root.length + 1)
    .split("/")
    .filter((part) => part !== "" && part !== ".");
}

function isPublicEntry(segments: string[]): boolean {
  if (segments.length === 2) return true;
  const last = segments[2];
  return segments.length === 3 && last !== undefined && ENTRY.test(last);
}

type Violation = "featureImportsApp" | "featureDeepImport" | null;

/** Which boundary, if any, an import from `file` to `target` breaks. */
export function violation(file: string[], target: string[]): Violation {
  const importerFeature = file[0] === "features" ? file[1] : undefined;
  if (importerFeature !== undefined && target[0] === "app") {
    return "featureImportsApp";
  }
  const targetFeature = target[0] === "features" ? target[1] : undefined;
  if (targetFeature !== undefined && !isPublicEntry(target)) {
    return importerFeature === targetFeature ? null : "featureDeepImport";
  }
  return null;
}

function literalValue(node: unknown): string | null {
  if (typeof node !== "object" || node === null) return null;
  const candidate = node as {
    type?: string;
    value?: unknown;
    expressions?: unknown[];
    quasis?: { value: { cooked?: string | null } }[];
  };
  if (candidate.type === "Literal" && typeof candidate.value === "string") {
    return candidate.value;
  }
  if (
    candidate.type === "TemplateLiteral" &&
    candidate.expressions?.length === 0 &&
    candidate.quasis?.length === 1
  ) {
    return candidate.quasis[0]?.value.cooked ?? null;
  }
  return null;
}

export const featureBoundaries: Rule.RuleModule = {
  meta: {
    type: "problem",
    schema: [
      {
        type: "object",
        properties: { srcRoot: { type: "string" } },
        required: ["srcRoot"],
        additionalProperties: false,
      },
    ],
    messages: {
      featureImportsApp: "features must not depend on app (Architecture §5.2).",
      featureDeepImport:
        'Import another feature only through its public interface "@/features/<name>" (Architecture §5.2).',
    },
  },
  create(context) {
    const options = context.options[0] as FeatureBoundariesOptions | undefined;
    const file = options
      ? fileSegments(context.filename, options.srcRoot)
      : null;
    if (file === null) return {};
    const directory = file.slice(0, -1);

    function check(node: Rule.Node, source: unknown): void {
      const specifier = literalValue(source);
      if (specifier === null) return;
      const target = targetSegments(specifier, directory);
      if (target === null) return;
      const broken = violation(file ?? [], target);
      if (broken !== null) context.report({ node, messageId: broken });
    }

    return {
      ImportDeclaration: (node) => {
        check(node, node.source);
      },
      ExportNamedDeclaration: (node) => {
        if (node.source) check(node, node.source);
      },
      ExportAllDeclaration: (node) => {
        check(node, node.source);
      },
      ImportExpression: (node) => {
        check(node, node.source);
      },
      // `import("…")` in a type position (typescript-eslint's TSImportType).
      TSImportType: (node: Rule.Node) => {
        const argument = (
          node as unknown as { argument?: { literal?: unknown } }
        ).argument;
        check(node, argument?.literal);
      },
    };
  },
};
