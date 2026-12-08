# Track B Benchmarks

| Field | Value |
|---|---|
| Purpose | Index for Track B — AI Coding Automation & Agentic Engineering: baseline, protocol, templates and results |
| Status | Approved (Stage 0, Block 0.4) |
| Version | 1.0 |
| Last updated | 2026-12-08 (TB-005 result recorded) |
| Related | [Project Brief §2](../PROJECT_BRIEF.md#2-engineering-tracks) · [Implementation Roadmap §8](../IMPLEMENTATION_ROADMAP.md#8-cross-cutting-tracks-and-concerns) · [Learning Roadmap §3](../LEARNING_ROADMAP.md#3-competencies-and-required-depth) · [Engineering Standards §7.2](../ENGINEERING_STANDARDS.md#72-deterministic-gates-vs-ai-assisted-review) |

**Measurement status:** five baseline runs recorded — [TB-001 / A-R001](results/TB-001-R001.md), `Aborted` (time limit), protocol deviated; [TB-002 / A-R001](results/TB-002-R001.md), `Invalid` (acceptance tooling defect); [TB-003 / A-R001](results/TB-003-R001.md), `Success`, compliant with observations, one correction iteration; [TB-004 / A-R001](results/TB-004-R001.md), `Aborted` (time limit; overnight developer interruption before manual acceptance), protocol deviated; [TB-005 / A-R001](results/TB-005-R001.md), `Success`, compliant with observations, one correction iteration. TB-001 and TB-002 are retained as historical evidence and are not eligible for strict comparison; the first-pass metrics of TB-003, TB-004 and TB-005 are eligible with caveats; the full lifecycles of TB-003 and TB-004 are exploratory only, and TB-005's is eligible with caveats. No optimized results and no comparisons exist yet.

## Purpose

Track B measures whether controlled Claude Code automation actually improves development outcomes — task success, quality, quality-gate pass rate, human intervention, correction iterations, time, tokens and estimated cost — on this project's real work. Automation is kept only when evidence shows practical value; no savings are claimed without measurements.

## Phases

| Phase | What it is | When |
|---|---|---|
| **Baseline** | Ordinary Claude Code development: minimal [`CLAUDE.md`](../../CLAUDE.md), direct task prompts, relevant canonical documentation, standard tools, deterministic quality gates | Several small, representative tasks during early implementation (from Stage 1) |
| **Incremental optimization** | One candidate improvement at a time (rules, skills, hooks, subagents, MCP, review, context engineering, headless execution — the Claude Agent SDK is a future candidate requiring an explicit technology decision), each measured against comparable tasks | After suitable baseline evidence exists, alongside Stages 1–10 |
| **Final comparison** | Controlled baseline vs optimized comparison and conclusions | Stage 11 |

## Documents

| Document | Content |
|---|---|
| [Baseline configuration](BASELINE_CONFIGURATION.md) | Intended baseline, effective configuration to record, inspection procedure, measurement limitations |
| [Benchmark protocol](BENCHMARK_PROTOCOL.md) | Objectives, configurations, fair-comparison rules, metric definitions, cost and quality evaluation, lifecycle, privacy |
| [Task template](TASK_TEMPLATE.md) | Definition of a benchmark task, frozen before execution |
| [Result template](RESULT_TEMPLATE.md) | Record of one run, plus a comparison table |
| [Run tooling](tools/README.md) | Prompt verification and deadline monitor, consolidated evidence collection, token usage extraction (from TB-002); terminal roles for runs |

## Tasks and results

| Task | Definition | Runs | Outcome |
|---|---|---|---|
| TB-001 — Typed backend application configuration | [TB-001](tasks/TB-001.md) (version 1, frozen) | [A-R001](results/TB-001-R001.md) — configuration A, 2026-12-02 | `Aborted` — time limit; protocol deviated; not eligible for strict comparison (exploratory only); implementation accepted after a post-limit continuation (outside the benchmark) |
| TB-002 — Health endpoint and response schema | [TB-002](tasks/TB-002.md) (version 1, frozen) | [A-R001](results/TB-002-R001.md) — configuration A, 2026-12-02 | `Invalid` — acceptance tooling defect; not eligible for strict comparison (exploratory only); implementation accepted after independent review; [lessons learned](results/TB-002-R001.md#lessons-learned) on validating acceptance tooling before freezing |
| TB-003 — PostgreSQL + pgvector + Docker Compose | [TB-003](tasks/TB-003.md) (version 1, frozen in `67cfeb8`) | [A-R001](results/TB-003-R001.md) — configuration A, 2026-12-03 | `Success` — compliant with observations; 12.3 min, one correction iteration, quality 13/14; first-pass metrics eligible with caveats, full lifecycle exploratory only (reviewer-induced confounder); implementation accepted and integrated (`77cdd71`) |
| TB-004 — Application shell and UI foundation | [TB-004](tasks/TB-004.md) (version 1, frozen in `62ec7a0`) | [A-R001](results/TB-004-R001.md) — configuration A, 2026-12-07 | `Aborted` — time limit (overnight developer interruption before manual acceptance); protocol deviated; first claim after 5.4 min with gates 7/7 and checks 20/20, quality 12/14 at the first claim; first-pass metrics eligible with caveats, full lifecycle not eligible; implementation accepted after a post-limit continuation and integrated (`3531ca3`) |
| TB-005 — Contract generation and drift detection | [TB-005](tasks/TB-005.md) (version 1, frozen in `dfcbf86`) | [A-R001](results/TB-005-R001.md) — configuration A, 2026-12-08 | `Success` — compliant with observations; first claim after 4.2 min with gates 15/15 and checks 17/18 (three YAML comments rejected by CHECK 02), one correction iteration, final acceptance after 29.0 of 40 min with checks 18/18, quality 13/14 at the first claim and 14/14 final; first-pass metrics and full lifecycle eligible with caveats; implementation accepted and integrated (`85bc2c6`) |

## Where artifacts belong

| Artifact | Location | Tracked |
|---|---|---|
| Task definitions and sanitized results | `docs/benchmarks/tasks/` and `docs/benchmarks/results/` | Yes — reviewed and sanitized before committing |
| Raw transcripts, raw usage exports, unsanitized logs, private notes | `.local/benchmarks/` | No — covered by the existing `/.local/` ignore rule |
| Temporary isolated working copies | Git worktrees outside the repository or under `.claude/worktrees/` | No — covered by existing ignore rules |

Ignore rules are a safeguard, not a security boundary: public evidence is reviewed before committing ([Security §7](../SECURITY.md#7-data-isolation-and-public-demo)).

## Relationship to the roadmaps

- [Implementation Roadmap §8](../IMPLEMENTATION_ROADMAP.md#8-cross-cutting-tracks-and-concerns): Track B starts in Stage 0 with the minimal `CLAUDE.md`, records measured task data throughout, adds automation incrementally and completes with the Stage 11 benchmark. Approved effort estimates are unchanged.
- [Learning Roadmap §3](../LEARNING_ROADMAP.md#3-competencies-and-required-depth): AI Coding Automation is a cross-cutting competency at D depth; the evidence is a reproducible comparison of tokens/cost, quality and human interventions.
