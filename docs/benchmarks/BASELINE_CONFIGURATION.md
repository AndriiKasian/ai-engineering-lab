# Track B — Baseline Configuration

| Field | Value |
|---|---|
| Purpose | Defines the intended Claude Code baseline and what must be recorded about the effective configuration before and during each benchmark run |
| Status | Approved (Stage 0, Block 0.4) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Related | [Benchmarks index](README.md) · [Benchmark protocol](BENCHMARK_PROTOCOL.md) · [Result template](RESULT_TEMPLATE.md) |

**Verification status:** no effective configuration has been inspected or recorded yet, and no benchmark has been executed. Nothing in this document describes a verified configuration.

## 1. Intended baseline

The baseline is ordinary Claude Code development on this repository:

- the minimal project-level [`CLAUDE.md`](../../CLAUDE.md) at a recorded commit;
- direct task prompts written from the [task template](TASK_TEMPLATE.md);
- the relevant canonical documentation for the task;
- the standard tools available in Claude Code;
- the deterministic quality gates available in the repository at that commit ([Engineering Standards §7](../ENGINEERING_STANDARDS.md#7-architecture-enforcement-and-quality-gates)).

**Excluded from the intended baseline:** project-specific modular rules, custom skills, hooks, subagents, project-specific MCP integrations, automated independent review and headless/SDK pipelines. These are candidates for the optimized configuration ([protocol §2](BENCHMARK_PROTOCOL.md#2-experimental-configurations)).

The baseline is not artificially weakened: Claude Code is used as a competent developer would use it, with the documentation and checks that exist.

## 2. Intended vs effective configuration

A minimal project `CLAUDE.md` does not guarantee a minimal environment. Claude Code may also load user-level or global instructions, settings, permissions, persistent memory, MCP servers, plugins, skills, hooks and subagents from outside the repository. The current development environment includes user-level integrations.

Policy:

- Global and user-level Claude Code settings are **not modified** and existing integrations are **not disabled** for benchmarking.
- Instead, the **effective configuration** of every run is inspected and recorded, and differences from the intended baseline are reported as confounding factors.
- Configurations being compared should share the same user-level environment, so that the project-level difference is what is measured. Unavoidable differences are recorded, not hidden.
- A **fresh session does not guarantee complete context isolation.** Persistent memory, inherited instruction files and other cross-session mechanisms can carry context between sessions; they are recorded where observable.

Three levels are recorded separately:

| Level | Meaning |
|---|---|
| **Available** | Tools and integrations installed or configured and therefore usable in the session |
| **Active / loaded** | Configuration actually loaded into the session: instruction files, memory, MCP servers connected, plugins, skills, hooks and subagents registered |
| **Used** | Tools, skills, hooks, subagents and MCP integrations actually invoked during the run, where observable |

## 3. Configuration to record

| Item | What to record | If not observable |
|---|---|---|
| Claude Code version | Version reported by the CLI | `Not available` |
| Model and model configuration | Model identifier and relevant settings (for example extended thinking or effort mode) as shown by Claude Code | `Not available` — never inferred |
| Permission and execution settings | Permission mode; whether commands require approval; sandboxing if shown | `Not recorded` with reason |
| Project `CLAUDE.md` revision | Commit hash of `CLAUDE.md` used | — (always recordable) |
| Repository starting state | Starting commit, branch or worktree, clean working tree confirmed | — (always recordable) |
| Available tools and integrations | Tool categories (file read/edit, shell, search, web) and available MCP servers, plugins, skills, hooks and subagents — by category; project-specific ones named | `Not available` |
| Active / loaded configuration | Instruction files loaded (project, user-level — presence and type only), MCP servers connected, plugins, skills, hooks and subagents registered | `Not available` |
| Persistent memory and inherited context | Whether persistent memory or other cross-session context mechanisms are enabled and whether they contain content plausibly relevant to the task — without copying content | `Not available` |
| Context supplied | Task prompt (stored privately) and documents referenced or attached | — |
| Session state | Fresh or continued session; prior conversation content relevant to the task | — |
| Used during the run | Tools, skills, hooks, subagents and MCP integrations actually invoked, with counts where observable | `Not available` |
| Environment and tooling | OS, shell, installed language runtimes and project tooling versions relevant to the task | `Not recorded` with reason |
| Measurement availability | Which metrics in [protocol §4](BENCHMARK_PROTOCOL.md#4-metric-definitions) can be measured, and whether token accounting covers the full lifecycle | — |

## 4. Inspection procedure

Before a run, the developer:

1. Confirms the repository starting state (`git status`, `git log -1`) and records the commit.
2. Records the Claude Code version from the CLI and the model shown in the session.
3. Uses Claude Code's own status and configuration views to list available and active MCP servers, plugins, skills, hooks, subagents and the permission mode.
4. Notes whether user-level instruction files, settings or persistent memory exist and whether they could plausibly affect the task — **without** copying their content.
5. Records the result in the run's [result record](RESULT_TEMPLATE.md) under "Effective configuration".

During and after the run, the developer records which tools, skills, hooks, subagents and MCP integrations were actually used, where the session output makes this observable.

Privacy rules for the inspection:

- Never record credentials, tokens, account identifiers, email addresses or private file paths.
- Summarize user-level and third-party integrations by category (for example "user-level MCP server: browser automation") rather than by configuration content.
- Never copy memory or instruction-file content into public records.
- Raw inspection output, if kept, goes to `.local/benchmarks/` only.

## 5. Known measurement limitations

- Token and cost information depends on what Claude Code reports for the session or account type; per-task attribution may be approximate, and full-lifecycle accounting may be incomplete.
- Subscription-based usage does not produce a per-task invoice; any monetary figure is an estimate ([protocol §5](BENCHMARK_PROTOCOL.md#5-cost-measurement)).
- Prompt caching, model updates and provider-side changes can affect tokens and behavior between runs.
- Subagent or background-task usage may not be separately visible, or may already be included in session totals.
- Inherited user-level configuration and persistent memory cannot be fully excluded; they are recorded instead.
- Active developer time depends on manual timekeeping and is recorded only when reliably measured.
