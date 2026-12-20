# AI Engineering Workflow

Version 0.1 (draft, configuration B candidate) · Last updated 2026-12-20

An opt-in working agreement for Claude Code tasks. It applies only to a task that names this file explicitly ("Follow `docs/AI_ENGINEERING_WORKFLOW.md`"). It is not loaded at startup, it does not change the root [`CLAUDE.md`](../CLAUDE.md), and it does not replace the [block protocol](IMPLEMENTATION_ROADMAP.md#9-block-execution-protocol) or the [Definition of Done](ENGINEERING_STANDARDS.md#8-definition-of-done-and-git-workflow).

Templates: [task](templates/TASK.md) · [report](templates/REPORT.md). Benchmark runs keep their own [task](benchmarks/TASK_TEMPLATE.md) and [result](benchmarks/RESULT_TEMPLATE.md) templates.

## 1. Roles

| Role | Responsibility |
|---|---|
| Owner | Priorities, scope, risk acceptance, exceptions ([§7.3](ENGINEERING_STANDARDS.md#73-exception-process)), approvals, commits and pushes. |
| Architect | Design, task specification and review of diffs and reports. |
| Claude Code | Executes one scoped task, runs the applicable checks and reports actual results. |
| Deterministic gates | Decide pass or fail ([§7.2](ENGINEERING_STANDARDS.md#72-deterministic-gates-vs-ai-assisted-review)): linters, type checks, boundary checks, tests, builds, contract drift, security scans ([§7.6](ENGINEERING_STANDARDS.md#76-continuous-integration), [`ci.yml`](../.github/workflows/ci.yml)). |

Tools handle mechanical checks; AI handles semantic judgment. AI review is advisory and never waives a gate. Mandatory checks and the block protocol stay unchanged.

## 2. Context

- **Targeted reads.** Start from the context table in `CLAUDE.md`, the [Decision Index](adr/DECISION_INDEX.md) and section headings. Read the sections a task needs, not whole large documents. Universal architecture guides are not startup context.
- **Reuse.** Reuse context already in the session when it is still fresh. Do not reread unchanged content.
- **Freshness is checked deterministically.**
  - Committed content: Git compares known revisions (`git diff --stat <known>..HEAD -- <paths>`).
  - Dirty or untracked content: a SHA-256 of the bytes against a recorded hash.
  - File metadata (size, modification time) is advisory only.
- **Limits.** A matching hash proves the bytes are unchanged; it cannot restore context that was lost (for example after compaction). Reuse a trusted delta plus its dependencies; otherwise reload the relevant sections.
- **Validation reuse.** Reuse an earlier check result only when its inputs, environment and gate policy are unchanged. Otherwise rerun it.

## 3. Recovery

To resume work, read selectively:

1. Git state: branch, HEAD, status, divergence.
2. [Project Status](PROJECT_STATUS.md): [current checkpoint](PROJECT_STATUS.md#current-checkpoint) and [next implementation action](PROJECT_STATUS.md#next-implementation-action).
3. [Roadmap](IMPLEMENTATION_ROADMAP.md) and the [Decision Index](adr/DECISION_INDEX.md) for the affected decisions.
4. The applicable validation commands ([§7.6](ENGINEERING_STANDARDS.md#76-continuous-integration)) and the approval rules (§1, [§8](ENGINEERING_STANDARDS.md#8-definition-of-done-and-git-workflow)).

Flag contradictions between these sources; do not resolve them silently. Never infer approval from an implementation, a passing check or a completed report. A worktree created from a historical base is not the current state of `main`; state the base in every report.

## 4. Execution

- **Scope.** Change only the allowed paths. No unrelated refactoring, speculative features or silent scope expansion. Ambiguous or missing requirements are reported, not guessed.
- **Blocking conditions.** Stop and report BLOCKED on: missing required inputs; a missing end marker when the task format requires one; a conflict with approved documents or rules; an unexpected change; a permission denial; a fix that would need changes outside scope.
- **In-scope failures.** When a check fails because of the task's own change, make one minimal correction inside scope and rerun the affected checks. A mandatory failure still unresolved after that blocks completion. Required gates are never skipped or weakened.
- **Diff review.** Review the actual diff, including untracked files, before reporting. Export it to the destination the task names.
- **Git.** Default: no stage, commit, push or history operations unless the task grants them.
- **Track B.** Do not change the root `CLAUDE.md`, the [baseline configuration](benchmarks/BASELINE_CONFIGURATION.md), benchmark tasks, tools, results or private evidence. Configuration B stays separable from configuration A ([protocol §2](benchmarks/BENCHMARK_PROTOCOL.md#2-experimental-configurations), [§3](benchmarks/BENCHMARK_PROTOCOL.md#3-fair-comparison)).

## 5. Pending

Not implemented; do not claim them: automated freshness or reuse checks, a unified validation command, documentation link validation in CI, hook- or permission-based scope enforcement, model routing for Claude Code tasks, and a benchmark evaluation of this workflow.
