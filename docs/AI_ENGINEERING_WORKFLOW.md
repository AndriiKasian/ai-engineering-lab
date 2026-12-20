# AI Engineering Workflow

Version 0.11 (draft, configuration B candidate) · Last updated 2026-12-20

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
- **Reuse.** Answer from context already in the session when its source is unchanged. Do not resend unchanged content. Check freshness only before relying on an earlier read, not before every tool call.
- **Freshness.** An observation is bound to this checkout, this session and one path.
  - Committed version: Git compares known revisions (`git diff --quiet <known> -- <path>`), and only after checking that the path has no index or working-tree change (`git status --porcelain -- <path>`).
  - Dirty or untracked file: compare the SHA-256 of the exact bytes at the last trusted read with the current bytes. `git status`, `git diff HEAD`, size and modification time do not show a second edit to an already dirty file.
  - A version counts as read only after its relevant content was read and its hash was the same before and after the read.
  - Unknown (no record), changed, unstable, deleted or unreadable inputs are never treated as unchanged.
- **Deltas.** For a changed input, load a trustworthy delta plus the content it depends on; otherwise reload the relevant sections. `git diff HEAD` is not a delta from an earlier dirty version.
- **Context loss.** A matching hash proves the bytes are unchanged; it does not restore content that left the context (for example after compaction). Re-read only the sections still needed.
- **Validation reuse.** Reuse an earlier check result only when its inputs, environment and gate policy are unchanged and the task does not require a fresh run.

Commands (opt-in, manual, run from the repository root; `<task>` and `<session>` are short IDs such as `OPT-02A` and `s1`):

```sh
python3 -B scripts/context-state.py hash <path>                          # 1. before the read: prints the SHA-256 only
python3 -B scripts/context-state.py record <task> <session> <path> <h1>  # 2. after the read: records only if the bytes still match h1
python3 -B scripts/context-state.py check <task> <session> <path>        # 3. later: UNCHANGED 0, CHANGED 1, UNKNOWN 3, UNREADABLE 4
```

- Pass `h1` from step 1 literally; each command is a separate process. State lives in `.local/context/<task>/<session>.json` and holds only root-relative paths, digests and a checkout digest, never content. One writer per session.
- **UNCHANGED** with the relevant content still in context: reuse it. **UNCHANGED** after context loss: re-read only the needed sections. **CHANGED**: use a trusted delta plus dependencies, or reload the relevant sections, then record again. **UNKNOWN** or **UNREADABLE**: never treat as unchanged.
- Any other nonzero status (invalid input or unsafe path 2, corrupt state 5, changed during read 6, write failure 7) is an error, not a result. Paths with symlinks, traversal or absolute form are refused.
- The CLI compares bytes only. It cannot know what the model still remembers and cannot prove that a read happened. Tests: `python3 -B scripts/tests/test_context_state.py`.

## 3. Recovery

To resume work, read selectively:

1. Git state: branch, HEAD, status, divergence.
2. [Project Status](PROJECT_STATUS.md): [current checkpoint](PROJECT_STATUS.md#current-checkpoint) and [next implementation action](PROJECT_STATUS.md#next-implementation-action).
3. [Roadmap](IMPLEMENTATION_ROADMAP.md) and the [Decision Index](adr/DECISION_INDEX.md) for the affected decisions.
4. The applicable validation commands ([§7.6](ENGINEERING_STANDARDS.md#76-continuous-integration)) and the approval rules (§1, [§8](ENGINEERING_STANDARDS.md#8-definition-of-done-and-git-workflow)).

Flag contradictions between these sources; do not resolve them silently. Never infer approval from an implementation, a passing check or a completed report. A worktree created from a historical base is not the current state of `main`; state the base in every report.

**Handoff.** `python3 -B scripts/session-recovery.py` prints a compact handoff built from the sources above (stdout only; tests: `python3 -B scripts/tests/test_session_recovery.py`). For a session without a checkout, write it with `--output .local/SESSION_RECOVERY.md`, or `.local/SESSION_RECOVERY-<name>.md` for a later refresh; existing files are never replaced.
- **Freshness.** The handoff carries an input fingerprint over HEAD, branch, index, working tree, the locally recorded upstream and the delta below. In a checkout, run `--check <fingerprint>` first: CURRENT means those inputs are unchanged, not that the handoff is complete or anything is approved; STALE means generate a new one. Without a checkout, it is a dated snapshot, never proof of the current state.
- **Recover only what is missing.** Fields marked UNKNOWN or NEEDS CONFIRMATION, or a coverage line marked PARTIAL, name the source to read or the decision to ask the Owner for. Read only those sections.
- **Repository state vs later decisions.** Owner or Architect decisions not yet in the canonical documents go in the optional, ignored `.local/SESSION_DELTA.md`; the handoff shows them separately under *Effective checkpoint*, attributed and labelled, next to the repository evidence. Without the file, recovery uses the repository only. The script reads the file and never edits it; it is not a second status document.
  - **Schema.** An optional `# ` title, then one `## D-NNN` heading per entry (unique) with exactly these lines: `- Source:` (role), `- Date:` (YYYY-MM-DD), `- Affects:` (the item; `Next permitted action` sets the next action), `- Recorded state:` (`not recorded`, or `<docs path> § <heading>: "<quoted text>"` that the repository still contains), `- Decision:`, `- Reconcile when:`, and optionally `- Status: superseded`. Anything else, an unsafe file or a generated handoff makes generation and `--check` fail.
  - **Labels.** An entry whose quoted state is still in the repository is *pending canonical reconciliation*; one whose quote is gone, or two active entries for one item, is NEEDS CONFIRMATION and authorises nothing. A stale entry never overrides a newer repository record. Entries grant no Git, execution or security permission.
  - **Reconcile.** At the next approved checkpoint, record each entry in its canonical document, then delete the entry only with Owner approval.

## 4. Execution

- **Scope.** Change only the allowed paths. No unrelated refactoring, speculative features or silent scope expansion. Ambiguous or missing requirements are reported, not guessed.
- **Blocking conditions.** Stop and report BLOCKED on: missing required inputs; a missing end marker when the task format requires one; a conflict with approved documents or rules; an unexpected change; a permission denial; a fix that would need changes outside scope.
- **In-scope failures.** When a check fails because of the task's own change, make one minimal correction inside scope and rerun the affected checks. A mandatory failure still unresolved after that blocks completion. Required gates are never skipped or weakened.
- **Diff review.** Review the actual diff, including untracked files, before reporting. Export it to the destination the task names.
- **Scope check (opt-in).** Before the first edit: `python3 -B scripts/check-scope.py snapshot <task> --allow <path> ...` (literal paths that are clean or absent). Before reporting: `verify <task>`; then `export <task>` writes `.local/reviews/<task>.diff`. Unrelated dirty work may exist and must stay identical. Exit 1 (unexpected change, index, branch or HEAD drift) is a blocking condition: report it, never restore it automatically. An allowed path that is already dirty cannot be snapshotted: report it instead of widening scope. Retry an export with `--name <file>.diff` or a fresh task ID; never rebase a snapshot. Repositories with `core.fileMode=false`, submodules or hidden index entries are refused (exit 2), as are export names that Git does not ignore. It is detection, not a sandbox: ignored files, changes reverted between checks and the content of allowed edits are not judged. Tests: `python3 -B scripts/tests/test_check_scope.py`.
- **Documentation check.** After changing Markdown in `README.md` or `docs/`, run `python3 -B scripts/check-docs.py` (local links, anchors, Decision Index; read-only). Exit 0 passes; 1 broken references, 2 execution error, 3 unverified constructs remain. Its docstring lists the supported scope and limits; it does not judge content. Tests: `python3 -B scripts/tests/test_check_docs.py`.
- **Validation.** `python3 -B scripts/validate.py <profile>` runs the project's checks; `--plan <profile>` shows commands, directories and prerequisites without running anything, and `--list` lists every check. Profiles: `docs`, `tooling` (the six test suites of the `scripts/` tools, each registered once: context-state, check-docs, check-scope, session-recovery, commit-reviewed and validate), `backend`, `frontend`, `contract`, `integration`, `e2e`, `security`, and `full` (each check once). Environment preparation is not part of it and is never installed automatically: `uv sync --locked` in `apps/api`, `corepack pnpm install --frozen-lockfile`, Node as pinned in [`ci.yml`](../.github/workflows/ci.yml), Docker for `integration`, Playwright browsers for `e2e`, Gitleaks and network access for `security`. A missing prerequisite runs nothing (exit 3); the first failure stops the run (`--keep-going` runs the rest) and every check not run is listed.
  - **CI mapping.** Each check step of `ci.yml` calls the same check by name in its original job (`--stream` keeps the output for the result annotations); `docs` and the whole `tooling` profile run in the backend job. Job setup, caches, triggers, permissions and the always-run container check stay in CI.
  - **Evidence levels.** A local run is evidence for this machine only (OPT-09: the six tooling suites and the `docs` check also passed on Python 3.12.7, the likely CI interpreter; Linux itself was not tested). The CI configuration is checked by tests and `actionlint`; a hosted run is evidence only once it has happened for the commit.
- **Reviewed commit (opt-in).** `python3 scripts/commit-reviewed.py --review <ID> --base <full HEAD> --sha256 <digest> --message "<message>"` checks a review export (`.local/reviews/<ID>.diff`) and, only with `--commit`, makes one local commit of exactly its paths. Without `--commit` it is a preview: it changes neither the index nor the working tree. Running it with `--commit` presumes the Owner approved that review and message; a passing preview never implies approval, and the script never pushes. The digest is supplied separately from the file (take it from the Owner's approval, not from the export itself).
  - **Checks.** The digest matches the review bytes; HEAD equals `--base` on a branch; the index equals HEAD; no merge, rebase, cherry-pick, revert or bisect is in progress; every reviewed path equals the result of applying the review to HEAD (bytes and executable bit), so edits inside or outside the reviewed hunks block it. Unrelated tracked and untracked changes are fingerprinted before and after and are never staged.
  - **Supported.** Text additions and modifications of regular files, including paths with spaces. Refused (exit 4): deletions, renames, symlinks, submodules, binary or non-UTF-8 files, Git filter, ident or encoding attributes, `core.fileMode=false`, sparse checkout, skip-worktree or assume-unchanged entries, new paths that Git ignores (checked with `git check-ignore`; a tracked file that matches an ignore rule may still be modified), and `CLAUDE.md`, `docs/benchmarks`, `.git`, `.local` or secret-bearing paths; commit those manually.
  - **Failure.** Hooks and signing run as configured, never bypassed. If the commit fails and nothing else touched the index, the script restores its own staging (exit 6); otherwise it leaves the index as found and says so. A commit that may have completed, or whose tree is not the reviewed one, is reported (exit 7), never undone or retried. Exit 2 invalid input, 3 blocked, 4 unsupported, 5 Git failure.
  - **Limits.** Another process changing the repository between the final check and the commit is detected only afterwards; a hook can still change the committed tree. Verification adds unreachable objects to the object database. Tests: `python3 -B scripts/tests/test_commit_reviewed.py`.
- **Git.** Default: no stage, commit, push or history operations unless the task grants them.
- **Model routing (opt-in, manual).** The developer or Architect picks the route; nothing classifies tasks automatically. Invoke `/aiel-simple <task>`, `/aiel-standard <task>` or `/aiel-complex <task>` with the complete task, typically the six sections of the [task template](templates/TASK.md); the skill receives it once as its argument, requests the skill's model for that one turn and stops with `BLOCKED` if no task is given. Runtime settings or restrictions may prevent the override.
  - **Haiku** (`aiel-simple`): mechanical edits, explicitly requested Git operations, routine validation and structured reporting; low-risk, fully specified tasks.
  - **Sonnet** (`aiel-standard`): the default implementation route; tests, documentation, ordinary debugging, bounded refactoring.
  - **Opus** (`aiel-complex`): complex reasoning, concurrency, security-sensitive implementation, difficult debugging, approved architecture changes.
  - **Fable:** only with the developer's explicit approval, selected directly (`/model`); no skill or configuration.
  - **Entering a task.** A short task goes inline: `/aiel-standard <task>` typed as one command. A long or multi-section task goes in `.local/tasks/<ID>.md`, invoked with an explicit command such as `/aiel-standard Execute .local/tasks/<ID>.md`; the skill then reads that file as its task. Inline and file-based entry were each observed to reach the skill on the Sonnet route (OPT-07.5, tests 01, 02, 04, 06).
  - **Long pasted text.** In OPT-07.5 (tests 03 and 05), a long multi-section task entered after `/aiel-standard` was answered by Opus instead of Sonnet. This was observed with `/aiel-standard` only; the exact cause and whether other routes are affected are not verified. No size threshold is known or guaranteed; if routing matters, use the file-based form. Check the model actually used rather than assuming the route.
  - **No automatic routing.** Nothing selects a route from task content or size. Route choice, approvals, benchmark isolation and Configuration A stay as defined above and in Track B.
  - **Limits.** The requested model covers the invoking turn only, when the runtime honours it; follow-ups return to the session model. Skills never invoke subagents, delegate, escalate or switch models; a task that needs a different route or a decision goes back to the Architect as BLOCKED. A route is not an authorization: scope, gates, approvals and the report convention are identical on every model. Responses from Haiku, Sonnet and Opus were observed once (OPT-07.3); an Opus override from a different default model is not verified.
- **Track B.** Do not change the root `CLAUDE.md`, the [baseline configuration](benchmarks/BASELINE_CONFIGURATION.md), benchmark tasks, tools, results or private evidence. Configuration B stays separable from configuration A ([protocol §2](benchmarks/BENCHMARK_PROTOCOL.md#2-experimental-configurations), [§3](benchmarks/BENCHMARK_PROTOCOL.md#3-fair-comparison)).

## 5. Pending

Not implemented; do not claim them: automatic freshness or reuse checks (the §2 CLI is opt-in and manual; agents are not forced to use it), verification of context recovery in a fresh Claude Code or ChatGPT session (the §3 handoff exists; recovery from it is untested), a hosted CI run of the `validate.py` routing, including the six tooling suites (configured and checked locally, not yet executed on GitHub), hook- or permission-based scope enforcement (the §4 scope check detects drift only when run), automatic model routing or task classification (the §4 routes are manual), and a benchmark evaluation of this workflow.
