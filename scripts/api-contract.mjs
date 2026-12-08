#!/usr/bin/env node
/**
 * Generated API contract: regeneration and drift check (Block 1.5, ADR-0004).
 *
 * Usage, from the repository root (through the root package.json scripts):
 *
 *   node scripts/api-contract.mjs generate   # corepack pnpm run contract:generate
 *   node scripts/api-contract.mjs check      # corepack pnpm run contract:check
 *
 * Both commands export the OpenAPI document with the backend exporter
 * (apps/api: `python -m app.openapi_export`) into a fresh temporary directory
 * and generate the TypeScript types from that temporary document with
 * openapi-typescript (default options). `generate` then copies the two results
 * over the committed artifacts; `check` compares them byte for byte with the
 * committed artifacts and writes nothing inside the repository.
 *
 * Artifacts (generated, committed, never edited by hand):
 *   packages/api-contract/openapi.json
 *   packages/api-contract/src/schema.ts
 *
 * Prepared environments are assumed (`corepack pnpm install --frozen-lockfile`
 * and, in apps/api, `uv sync --locked`): nothing is installed or synchronized
 * (`uv run --locked --no-sync`) and Python bytecode writing is disabled. No
 * server, database, network access or other external service is used.
 * Temporary files go to the system temporary directory (TMPDIR is honoured) and
 * are removed on success, drift and error.
 *
 * Exit codes of `check`: 0 synchronized, 1 drift (each stale or missing artifact
 * is named), 2 execution or tooling error. `generate` exits 0 on success and 2
 * on error.
 */

import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const EXIT_OK = 0;
const EXIT_DRIFT = 1;
const EXIT_ERROR = 2;

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const apiDir = join(repoRoot, "apps", "api");
const packageDir = join(repoRoot, "packages", "api-contract");

/** The two generated artifacts, in generation order. */
const artifacts = [
  { name: "openapi.json", committed: join(packageDir, "openapi.json") },
  { name: "schema.ts", committed: join(packageDir, "src", "schema.ts") },
];

class ToolError extends Error {}

let tempDir = null;
const children = new Set();

function removeTempDir() {
  if (tempDir !== null) {
    rmSync(tempDir, { recursive: true, force: true });
    tempDir = null;
  }
}

function display(path) {
  return relative(repoRoot, path) || ".";
}

/** Run a command to completion; its output is shown only if it fails. */
function run(description, command, args, options) {
  return new Promise((resolvePromise, rejectPromise) => {
    let output = "";
    let child;
    try {
      child = spawn(command, args, { ...options, stdio: ["ignore", "pipe", "pipe"] });
    } catch (error) {
      rejectPromise(new ToolError(`${description}: cannot start ${command}: ${error.message}`));
      return;
    }
    children.add(child);
    child.stdout.on("data", (chunk) => (output += chunk));
    child.stderr.on("data", (chunk) => (output += chunk));
    child.on("error", (error) => {
      children.delete(child);
      rejectPromise(new ToolError(`${description}: cannot start ${command}: ${error.message}`));
    });
    child.on("close", (code, signal) => {
      children.delete(child);
      if (code === 0) {
        resolvePromise();
        return;
      }
      const status = signal === null ? `exit code ${code}` : `signal ${signal}`;
      const details = output.trim() === "" ? "" : `\n${output.trimEnd()}`;
      rejectPromise(new ToolError(`${description} failed (${status})${details}`));
    });
  });
}

/** Locate the openapi-typescript CLI installed for the contract package. */
function openapiTypescriptCli() {
  const moduleDir = join(packageDir, "node_modules", "openapi-typescript");
  let manifest;
  try {
    manifest = JSON.parse(readFileSync(join(moduleDir, "package.json"), "utf8"));
  } catch (error) {
    throw new ToolError(
      `openapi-typescript is not installed for ${display(packageDir)} ` +
        `(run corepack pnpm install --frozen-lockfile): ${error.message}`,
    );
  }
  const bin =
    typeof manifest.bin === "string" ? manifest.bin : manifest.bin?.["openapi-typescript"];
  if (typeof bin !== "string") {
    throw new ToolError("openapi-typescript declares no openapi-typescript executable");
  }
  return join(moduleDir, bin);
}

/**
 * Export the OpenAPI document and generate the TypeScript types from it, both
 * into `outDir`. Returns the paths of the two generated files.
 */
async function regenerate(outDir) {
  const openapiPath = join(outDir, "openapi.json");
  const schemaPath = join(outDir, "schema.ts");

  await run(
    "OpenAPI export (apps/api: uv run --locked --no-sync python -m app.openapi_export)",
    "uv",
    ["run", "--locked", "--no-sync", "python", "-m", "app.openapi_export", "--output", openapiPath],
    { cwd: apiDir, env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" } },
  );

  // Run in the temporary directory so that no configuration file of the
  // repository (such as redocly.yaml) can change the default options.
  await run(
    "TypeScript generation (openapi-typescript)",
    process.execPath,
    [openapiTypescriptCli(), openapiPath, "--output", schemaPath],
    { cwd: outDir },
  );

  return [openapiPath, schemaPath];
}

/** Read a file; `null` when it does not exist, ToolError on any other failure. */
function readOptional(path) {
  try {
    return readFileSync(path);
  } catch (error) {
    if (error.code === "ENOENT") {
      return null;
    }
    throw new ToolError(`cannot read ${display(path)}: ${error.message}`);
  }
}

function readRequired(path) {
  try {
    return readFileSync(path);
  } catch (error) {
    throw new ToolError(`cannot read generated ${path}: ${error.message}`);
  }
}

async function generate() {
  const generated = (await regenerate(tempDir)).map(readRequired);
  artifacts.forEach((artifact, index) => {
    try {
      writeFileSync(artifact.committed, generated[index]);
    } catch (error) {
      throw new ToolError(`cannot write ${display(artifact.committed)}: ${error.message}`);
    }
  });
  for (const artifact of artifacts) {
    console.log(`contract:generate: wrote ${display(artifact.committed)}`);
  }
  return EXIT_OK;
}

async function check() {
  const generated = (await regenerate(tempDir)).map(readRequired);
  const committed = artifacts.map((artifact) => readOptional(artifact.committed));

  const drift = [];
  artifacts.forEach((artifact, index) => {
    if (committed[index] === null) {
      drift.push(`${display(artifact.committed)} (missing)`);
    } else if (!committed[index].equals(generated[index])) {
      drift.push(`${display(artifact.committed)} (out of date)`);
    }
  });

  if (drift.length === 0) {
    console.log("contract:check: the API contract artifacts are up to date.");
    return EXIT_OK;
  }
  console.error("contract:check: API contract drift detected:");
  for (const entry of drift) {
    console.error(`  - ${entry}`);
  }
  console.error("Run `corepack pnpm run contract:generate` and commit the result.");
  return EXIT_DRIFT;
}

function onSignal(signal) {
  for (const child of children) {
    child.kill(signal);
  }
  removeTempDir();
  console.error(`api-contract: interrupted by ${signal}`);
  process.exit(EXIT_ERROR);
}

async function main(argv) {
  const commands = { generate, check };
  const [commandName, ...rest] = argv;
  const command = Object.hasOwn(commands, commandName ?? "") ? commands[commandName] : undefined;
  if (command === undefined || rest.length > 0) {
    console.error("usage: node scripts/api-contract.mjs <generate|check>");
    return EXIT_ERROR;
  }

  process.on("SIGINT", onSignal);
  process.on("SIGTERM", onSignal);
  try {
    tempDir = mkdtempSync(join(tmpdir(), "aiel-api-contract-"));
    return await command();
  } catch (error) {
    const message = error instanceof ToolError ? error.message : (error?.stack ?? String(error));
    console.error(`contract:${commandName}: error: ${message}`);
    return EXIT_ERROR;
  } finally {
    try {
      removeTempDir();
    } catch (error) {
      console.error(`contract:${commandName}: cannot remove ${tempDir}: ${error.message}`);
      process.exitCode = EXIT_ERROR;
    }
  }
}

const exitCode = await main(process.argv.slice(2));
process.exitCode = Math.max(process.exitCode ?? 0, exitCode);
