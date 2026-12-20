# <ID> — <title>
Model: <simple | standard | complex>

Follow `docs/AI_ENGINEERING_WORKFLOW.md`. All paths in this task resolve from the repository root, wherever the task file is stored (for example `.local/tasks/`). This task format requires an end marker: verify the last nonblank line is exactly "END OF TASK" before acting; stop if it is missing. The `Model:` line (chosen by the author, never inferred) selects the route `/aiel-<model>`; save the task with `python3 -B scripts/create-task.py`, which checks this structure.

## Objective

<One or two sentences: the outcome and why.>

## Scope

- Base: `<commit>`. Worktree: `<absolute path>` (branch `<branch>`).
- Allowed paths: `<paths>`.
- Excluded paths: `<paths>`; everything else is excluded by default.
- Targeted references: `<document#section>` (sections, not whole documents).
- Git permissions: none (no stage, commit, push or history operations) unless listed here: `<permissions>`.

## Delta

1. <Change, smallest step first.>
2. <Change.>

## Constraints

- Stay within scope; no unrelated refactoring or speculative changes.
- Stop and report BLOCKED on: missing required inputs or end marker, a conflict with approved documents or rules, an unexpected change, a permission denial, a fix outside scope, `<task-specific condition>`.
- For an in-scope failure caused by this task: one minimal correction, then rerun the affected checks. An unresolved mandatory failure blocks completion.
- Preserve Track B artifacts and the root `CLAUDE.md`. No secrets or private configuration in outputs.

## Acceptance Criteria

- <Observable, checkable criterion.>
- Only the allowed paths changed.

## Validation

- Checks: `<existing commands from the repository>`.
- Diff: review including untracked files; export to `<diff destination>`.
- Report: `docs/templates/REPORT.md`, budget `<75 | 150 | 300>` words.

END OF TASK
