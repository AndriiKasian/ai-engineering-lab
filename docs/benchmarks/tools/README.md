# Track B — Run Tooling

Small, standard-library scripts used by the developer during a benchmark run, introduced with [TB-002](../tasks/TB-002.md) to address the process problems recorded in [TB-001 / A-R001](../results/TB-001-R001.md). They are measurement tooling, not agent configuration: they run in separate terminals from a private copy in `.local/benchmarks/`, never inside the measured session or its worktree, and they add no skills, hooks, subagents or MCP integrations.

| Script | Purpose | Replaces in TB-001 |
|---|---|---|
| [`run_monitor.py`](run_monitor.py) | Finds the session transcript by session identifier, records start and deadline from the prompt entry, verifies the received prompt against the frozen prompt character by character, warns at 10, 5 and 1 minutes, announces the deadline and logs candidate completion claims (classified by the developer). It never stops the agent; stopping is a developer action | Manual clipboard paste and manual timekeeping |
| [`evidence.sh`](evidence.sh) | One command per completion claim: snapshot (same steps as the frozen TB-001 snapshot script, start commit as a parameter), seven gates, the task's acceptance script and a consolidated `summary.txt`; stages are never overwritten. Version 2 (TB-004) selects the gate set with `EVIDENCE_GATES`: `api` (default, the backend gates, unchanged) or `web` (the frontend gates with Node.js 24 and Corepack pnpm; the build writes into the stage directory). Its verdict is fail-closed: `OVERALL: PASS` (exit 0) only with a complete snapshot (every snapshot and hashing step succeeded), each of the seven expected gates exactly once with exit 0, and, when an acceptance script is given, exit 0 and well-formed, unique, all-`PASS` check lines (for TB-002 to TB-004 exactly their check IDs); missing, duplicate, malformed or aborted evidence fails. Version 3 (TB-005) adds `full`: frozen install, the six backend gates, the five other frontend gates, `contract:check`, the API contract package typecheck (`--fail-if-no-match`) and `git diff --check`, 15 mandatory gates; `api` and `web` are unchanged, and it knows TB-005's check IDs 01–18. TB-001 to TB-004 keep the version extracted from their own definition commits | Separate snapshot and acceptance runs |
| [`usage.py`](usage.py) | Deduplicated token usage per time window (official run, post-limit continuation), with explicit reporting of every gap; reports model, tier, speed and region per window; an estimate only from rates given for the recorded model (no built-in prices), withheld for mixed windows | Ad hoc transcript analysis |

Each task definition records the SHA-256 of the versions it uses; a run uses the copies extracted from its definition commit. Changing a script after a task is frozen requires a new task version for that task.

Desktop notifications (`run_monitor.py --notify`) are optional; terminal output is sufficient. Run the scripts from a shell that is not inside a Claude Code session: a child session that inherits `CLAUDE_CODE_*` variables may not save its transcript.

## Terminal roles

Benchmark runs follow the permanent terminal and session isolation policy in [Engineering Standards §8.1](../../ENGINEERING_STANDARDS.md#81-terminal-and-session-isolation), which applies from TB-003's closure onwards; it does not change frozen task definitions or scripts.

| Terminal | Use in a run |
|---|---|
| A — primary shell (permanent, main repository on `main`) | Preparation (worktree creation, private tooling copies, checksums, image pre-pulls), `evidence.sh` at each completion claim, post-processing and integration. Worktree commands use `git -C "$W"` or a scoped subshell, never `cd "$W"` in the shell itself |
| B — benchmark Claude Code session (temporary) | Inspection session and measured session, started inside the worktree |
| C — benchmark monitor (temporary) | `run_monitor.py` |
| D — benchmark shell (temporary, optional) | Ad hoc inspection inside the worktree (for example its Docker resources) |

Main Claude Code (the permanent primary session in the main repository) never participates in the measured implementation. Each runbook command states its terminal. Close terminals B, C and D once the run and its evidence collection are complete.
