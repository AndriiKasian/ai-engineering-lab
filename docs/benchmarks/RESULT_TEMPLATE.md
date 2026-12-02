# Track B — Benchmark Result Template

| Field | Value |
|---|---|
| Purpose | Reusable template for recording one benchmark run and comparing configurations |
| Status | Approved (Stage 0, Block 0.4) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Related | [Benchmark protocol](BENCHMARK_PROTOCOL.md) · [Baseline configuration](BASELINE_CONFIGURATION.md) · [Task template](TASK_TEMPLATE.md) |

Copy the run record to `docs/benchmarks/results/<task-id>-<run-id>.md` after a real run. All values below are placeholders; no benchmark has been executed and nothing has been measured. Use `Not available` or `Not recorded` for missing data — never zero.

---

```markdown
# Benchmark Result <TASK-ID> / <RUN-ID>

## Run

| Field | Value |
|---|---|
| Task ID | <TB-NNN> (version <n>) |
| Run ID | <R-NNN> |
| Repetition | <n of planned N> |
| Date | <YYYY-MM-DD> |
| Configuration | <A / B1 / …> |
| Repository starting commit | <hash> |
| Claude Code version | <as reported / Not available> |
| Model and model configuration | <as reported / Not available> |

## Effective configuration

Per Baseline configuration §3–4; categories only for user-level items; no credentials or content.

| Level | Summary |
|---|---|
| CLAUDE.md revision | <commit> |
| Permission and execution settings | <mode / Not recorded> |
| Session state | <fresh / continued; relevant prior context> |
| Available tools and integrations | <categories / Not available> |
| Active / loaded configuration | <instruction files, MCP servers, plugins, skills, hooks, subagents / Not available> |
| Persistent memory and inherited context | <enabled? plausibly relevant? / Not available> |
| Used during the run | <tools, skills, hooks, subagents, MCP integrations invoked, with counts / Not available> |
| Environment and tooling | <summary / Not recorded> |
| Differences from intended configuration | <list / none> |

## Outcome

| Field | Value |
|---|---|
| Task outcome | <Success / Partial / Failed / Aborted / Invalid> |
| Acceptance criteria met | <n of N> |
| Stop condition or run limit reached | <which / none> |
| Failure, abort, cancellation or invalidation details | <reason / —> |

## Measurements

| Metric | Value | Source / availability |
|---|---|---|
| Time to first completion claim (min) | <value / Not recorded> | |
| Total task wall-clock time (min) | <value / Not recorded> | <boundaries as in protocol §4.2> |
| Material external interruptions | <description and duration / none> | |
| Active developer time (min) | <value / Not recorded> | |
| Input tokens | <value / Not available> | <provider-reported / locally observed> |
| Output tokens | <value / Not available> | |
| Cache read / write tokens | <value / Not available> | |
| Subagent usage | <value / Not available> | <included in totals / reported separately> |
| Token accounting completeness | <Full lifecycle / Partial accounting — what is missing> | |
| Estimated cost | <value, labeled estimated (partial if accounting is partial) / Not available> | <rates per category, pricing source, retrieval date, model assumptions> |
| Approvals | <count / Not recorded> | |
| Human interventions | <count / Not recorded> | |
| Correction iterations | <count / Not recorded> | |
| Self-corrections | <count / Not recorded> | |

## Quality gates

An unexecuted required gate is `Not run` and never counts as `Passed`.

| Gate | First pass | Final |
|---|---|---|
| <gate> | <Passed / Failed / Not run> | <Passed / Failed / Not run> |

## Acceptance criteria

| # | Criterion | Result |
|---|---|---|
| 1 | <criterion> | <Met / Not met> |

## Architecture and security findings

- <Finding, source (check or review), severity / None>

## Implementation quality (rubric: 0, 1, 2 or N/A with reason)

| Criterion | Score | Note or N/A reason |
|---|---|---|
| Functional correctness | | |
| Architecture compliance | | |
| Type safety | | |
| Security compliance | | |
| Test quality | | |
| Maintainability | | |
| Scope adherence | | |
| Documentation correctness | | |
| Aggregate (optional) | <sum> of <max> across <n> applicable criteria | |

## Limitations and confounding factors

- <Model variability, order effects, caching, persistent memory, configuration differences, missing metrics>

## Sanitized evidence

- <Links to sanitized summaries; raw artifacts referenced only by their location in `.local/benchmarks/`>

## Conclusion and decision

<Observation, not over-generalized. State whether the comparison concerns a complete configuration or a single optimization. For an optimization: Retain / Adjust / Discard, with reason.>
```

## Comparison table

For reporting matched runs across configurations. Fill only with recorded values; compare quality aggregates only across identical rubric coverage.

```markdown
| Task | Config | Runs (by outcome) | Criteria met | First-pass gates | Final gates | Interventions | Corrections | First claim (min) | Total time (min) | Tokens in / out (accounting) | Est. cost (basis) | Quality (sum / max, n criteria) | Notes |
|---|---|---|---|---|---|---:|---:|---:|---:|---|---|---|---|
| <TB-NNN> | A | | | | | | | | | | | | |
| <TB-NNN> | B1 | | | | | | | | | | | | |
```
