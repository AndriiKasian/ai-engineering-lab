# Track B — Benchmark Task Template

| Field | Value |
|---|---|
| Purpose | Reusable template for defining a benchmark task before any run |
| Status | Approved (Stage 0, Block 0.4) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Related | [Benchmark protocol](BENCHMARK_PROTOCOL.md) · [Result template](RESULT_TEMPLATE.md) |

Copy this template to `docs/benchmarks/tasks/<task-id>.md` when defining a real task. Freeze it before the first run; later changes require a new task version and invalidate earlier comparisons. No benchmark task has been defined yet.

---

```markdown
# Benchmark Task <TASK-ID>

| Field | Value |
|---|---|
| Task ID | <TB-NNN> |
| Version | <1> |
| Category | <backend endpoint / migration / frontend feature / bug fix / test addition / refactor / documentation> |
| Related implementation stage and block | <Stage N, Block N.N> |
| Starting commit | <hash> |
| Frozen on | <YYYY-MM-DD> |

## Objective

<One or two sentences: what the task achieves.>

## Requirements

- <Functional requirement>

## Allowed scope

- Files or modules that may change: <list>
- Out of scope: <list>

## Required context

- <Canonical documents or sections the prompt references>

## Constraints

- <Architecture, security, technology or process constraints>

## Acceptance criteria

1. <Verifiable criterion>

## Required deterministic checks

- <Exact commands that exist at the starting commit, run via `uv run` or `corepack pnpm`>

## Rubric applicability

- Criteria marked N/A for this task, with reason: <criterion — reason / none>

## Expected deliverables

- <Code, tests, documentation updates>

## Complexity rationale

<Why the task is small and representative; expected files touched; expected difficulty.>

## Comparison strategy

- Pairing: <identical task in isolated worktrees / equivalent task TB-NNN>
- Equivalence rationale (if not identical): <scope, files, checks, difficulty>
- Configurations compared: <A / B1 / …>
- Planned repetitions per configuration (fixed in advance, equal for all configurations): <n>

## Run limits (identical for all compared configurations)

| Limit | Value |
|---|---|
| Time limit (total task wall-clock) | <minutes> |
| Correction-iteration limit | <count> |
| Token or cost budget | <value / none> |
| Unavoidable differences between configurations | <description / none> |

## Task prompt

<The exact initial prompt. Store privately in `.local/benchmarks/` if it contains private material; reference it here.>

## Stop conditions

- <For example: run limit reached, destructive or out-of-scope action, gate failure that cannot be resolved>
```
