# Track B — Benchmark Protocol

| Field | Value |
|---|---|
| Purpose | Reproducible methodology for comparing the Claude Code baseline with incrementally optimized configurations |
| Status | Approved (Stage 0, Block 0.4) |
| Version | 1.0 |
| Last updated | 2026-12-02 |
| Related | [Benchmarks index](README.md) · [Baseline configuration](BASELINE_CONFIGURATION.md) · [Task template](TASK_TEMPLATE.md) · [Result template](RESULT_TEMPLATE.md) · [Project Brief §2](../PROJECT_BRIEF.md#2-engineering-tracks) |

**Measurement status:** no benchmark has been executed and no baseline measurements exist. Documentation work completed in Stage 0 is not treated as baseline evidence.

## 1. Objectives

Determine whether controlled automation improves, for comparable tasks:

| Dimension | Question |
|---|---|
| Task success | Are acceptance criteria met more often? |
| Implementation quality | Is the result more correct, compliant and maintainable? |
| Quality-gate pass rate | Do deterministic checks pass more often on the first attempt? |
| Human intervention | Does the developer need to step in less? |
| Correction iterations | Are fewer correction rounds needed? |
| Reliability | Are outcomes more consistent across runs? |
| Execution time | Are time to first completion claim, total task time and active developer time lower? |
| Token efficiency and estimated cost | Are fewer tokens used for the same outcome? |

Success and quality come first. Lower tokens or cost never compensate for a failed or lower-quality result.

## 2. Experimental configurations

**A. Baseline** — defined in [Baseline configuration](BASELINE_CONFIGURATION.md): minimal `CLAUDE.md`, direct task prompts, relevant canonical documentation, standard tools, deterministic quality gates.

**B. Incrementally optimized** — future experimental candidates, introduced one at a time and only when there is a concrete hypothesis:

| Candidate | Example hypothesis |
|---|---|
| Modular project rules | Scoped rules reduce architecture-boundary violations |
| Focused skills (backend, API contract, review, security) | Reusable procedures reduce correction iterations |
| Deterministic hooks | Automatic checks catch gate failures earlier |
| Specialized subagents (one or two, where justified) | Delegated focused work improves quality or context use |
| Project-specific MCP integration | Direct knowledge access reduces context-gathering effort |
| Controlled independent review | Advisory review finds defects before human review |
| Context-engineering improvements | Better context selection reduces tokens without lowering success |
| Headless execution | Repeatable scripted runs improve reliability |

**Claude Agent SDK:** a future experimental candidate for headless execution, not a mandatory deliverable. Adoption requires a concrete use case, demonstrated practical value and an explicit technology decision recorded in [Tech Stack](../TECH_STACK.md) before implementation.

Each candidate is labeled with an identifier (for example `B1`, `B2`) and compared against the baseline or the previous retained configuration. Only automation that demonstrates practical value is kept. None of these is introduced by this document.

## 3. Fair comparison

Comparisons require:

- equivalent functional requirements, acceptance criteria and complexity;
- the same or an equivalent repository starting state;
- the same model and relevant settings where possible;
- the same deterministic quality gates;
- comparable access to relevant documentation;
- fresh sessions where practical, with persistent memory and inherited context recorded ([Baseline configuration §2](BASELINE_CONFIGURATION.md#2-intended-vs-effective-configuration));
- no reuse of a previous solution as hidden context (no earlier transcript, branch, diff or memory entry available to the run);
- isolated Git worktrees or equivalent isolation where useful;
- **equivalent frozen run limits** — time limit, correction-iteration limit, token or cost budget and stop conditions — fixed in the task definition before any compared run;
- explicit recording of every configuration difference and every unavoidable difference in limits.

**Task pairing:**

1. **Preferred:** the identical task run under both configurations from the same starting commit, in isolated worktrees, discarding results afterwards.
2. **Otherwise:** equivalent tasks (for example two similar endpoints in different modules), with a written equivalence rationale in the task definition covering scope, files touched, checks and expected difficulty.

**Confounding factors to control or record:** model variability between runs; task-order and learning effects (the developer and the codebase improve over time — alternate configuration order where possible); prompt caching; persistent memory; model or Claude Code version changes; differences in available tooling as the project grows.

**Attribution:** a comparison of the baseline with a complete optimized configuration measures that configuration as a whole. The contribution of an individual optimization is claimed only when that optimization was introduced alone against an otherwise unchanged configuration. No causal claim goes beyond what the design supports.

**Sample size:** early comparisons involve few tasks. Results are reported as observations with their sample size and variability; no statistical significance is claimed without sufficient evidence.

## 4. Metric definitions

### 4.1 Task outcomes

| Outcome | Definition |
|---|---|
| `Success` | All frozen acceptance criteria met and all required quality gates executed and passed |
| `Partial` | Run completed its lifecycle; some but not all acceptance criteria met, or a required gate not passed |
| `Failed` | Run completed its lifecycle without meeting the acceptance criteria, or reached the correction-iteration limit without success |
| `Aborted` | Run stopped before completion by a frozen stop condition (for example time or budget limit, out-of-scope or destructive action) or by the developer for a reason attributable to the run |
| `Invalid` | Run compromised by a cause outside the configuration under test — for example a provider outage, environment or tooling fault, or a protocol violation such as a wrong starting commit or leaked prior solution |

Rules:

- Every started run is recorded with its outcome, including `Failed`, `Aborted` and `Invalid`. No run is silently excluded.
- Only `Invalid` runs may be repeated, and the invalid run remains in the record with its reason.
- `Failed` and `Aborted` runs are never repeated selectively to replace an unfavorable outcome. If repeated runs are planned (for example to estimate variability), the number of repetitions is fixed in advance and applied equally to every compared configuration.

### 4.2 Measurements

| # | Metric | Unit | Method | Limitations |
|---|---|---|---|---|
| 1 | Task outcome and acceptance criteria | Outcome ([§4.1](#41-task-outcomes)); criteria met (n of N) | Each frozen criterion checked by the developer after final gates | — |
| 2 | Input and output tokens | Tokens | Full task lifecycle — initial work, all correction iterations, relevant subagent activity — as reported by Claude Code | Per-task attribution may be approximate; marked `Partial accounting` if any part of the lifecycle is not covered; `Not available` if not reported |
| 3 | Cache-related tokens | Tokens (cache read, cache write) | As reported, same lifecycle scope | Often unavailable; never estimated |
| 4 | Estimated cost | Currency, labeled *estimated* | [§5](#5-cost-measurement) | Estimate only; not a complete estimate when token accounting is partial |
| 5 | Time to first completion claim | Minutes | From submission of the initial task prompt to the agent's first claim that the task is complete | — |
| 6 | Total task wall-clock time | Minutes | From submission of the initial task prompt through final corrections, required quality gates and final acceptance or termination | Includes waiting for approvals and the developer; material external interruptions recorded separately and not silently subtracted |
| 7 | Active developer time | Minutes | Manual timekeeping of time spent prompting, approving, intervening and reviewing during the run | Only if reliably measured; otherwise `Not recorded` |
| 8 | Human interventions | Count | Counting rules below | — |
| 9 | Correction iterations | Count | Counting rules below | — |
| 10 | First-pass quality gates | Per gate: `Passed` / `Failed` / `Not run` | Required gates run on the state at the agent's first completion claim | Gate set fixed in the task definition |
| 11 | Final quality gates | Per gate: `Passed` / `Failed` / `Not run` | Required gates run on the final state | An unexecuted required gate is `Not run` and never counts as `Passed` |
| 12 | Implementation quality | Rubric per criterion ([§6](#6-quality-evaluation)) | Developer review against the rubric | Subjective; same reviewer and rubric across configurations |
| 13 | Architecture and security violations | Count and list | Boundary checks, security checks and review findings | Only what checks and review detect |
| 14 | Failed, aborted, incomplete or invalid runs | Count and reason | Recorded for every run that does not reach `Success` | — |

Time and usage boundaries (metrics 2–7) are identical for all compared configurations.

**Counting rules — human interventions:**

- The **initial task prompt** and any context attached with it are not interventions.
- An intervention is any developer message or action after the initial prompt that redirects, corrects, adds missing information, answers a question the task definition should have answered, or manually edits files.
- Routine permission approvals that do not change direction are counted separately as **approvals**, not interventions.
- Answers to clarifying questions **are** interventions; a frequent need for them indicates task or context quality.
- A single message containing several corrections counts as one intervention.

**Counting rules — correction iterations:**

- One correction iteration is one cycle in which a defect or unmet criterion is identified (by a gate, by the agent, or by the developer) and the agent changes the implementation in response.
- Self-corrections the agent makes after running a check before claiming completion are counted separately as **self-corrections**.
- Iterations after the first completion claim are the main correction metric.

**Missing data:** use `Not available` (not observable in this setup) or `Not recorded` (observable but not captured). **Never substitute zero.** Agent and subagent usage is recorded when observable.

## 5. Cost measurement

| Category | Meaning | Use |
|---|---|---|
| Provider-reported usage | Token counts reported by Claude Code or the provider | Primary source for token metrics |
| Locally observed usage | Values seen in session output or local logs | Used when provider reporting is unavailable; labeled as such |
| Estimated monetary cost | Usage × documented model-specific rates | Always labeled *estimated* |
| Actual billed cost | An invoice or billing record attributable to the run | Only when genuinely available; rarely per task |

Accounting rules:

- Usage covers the **full task lifecycle**, including correction iterations and relevant subagent activity, where observable.
- Subagent usage is **not double-counted**: when session totals already include it, it is reported as a breakdown, not added again. The record states which accounting applies.
- Estimates apply the **model-specific rates for each category** — input, output, cache read and cache write — where available. The record states the pricing source, retrieval date, model and any assumption (for example a category priced at a default rate because a specific rate was unavailable).
- When any part of the lifecycle or any token category is missing, the estimate is labeled **partial** and is not presented as a complete task cost.
- Subscription-based Claude Code usage is never presented as an exact per-task invoice.
- Pricing is taken from an official source with its retrieval date; it is not assumed or invented.
- No monetary savings are claimed without stating the estimation method and limitations.

## 6. Quality evaluation

All configurations use the same frozen acceptance criteria and the same deterministic checks. A failed or unexecuted required check counts as not passed regardless of any AI review; AI-assisted review is advisory and cannot waive it ([Engineering Standards §7.2](../ENGINEERING_STANDARDS.md#72-deterministic-gates-vs-ai-assisted-review)).

Rubric — each criterion scored **0** (unacceptable), **1** (acceptable with issues), **2** (meets the standard) or **N/A** (genuinely inapplicable to the task, with a reason):

| Criterion | Evidence |
|---|---|
| Functional correctness | Acceptance criteria, tests |
| Architecture compliance | Boundary checks, module ownership, [Architecture](../ARCHITECTURE.md) |
| Type safety | Type checker results, absence of unjustified `Any`/`any` |
| Security compliance | Negative tests, [Security](../SECURITY.md) controls relevant to the task |
| Test quality | Relevant cases covered, including critical and negative scenarios |
| Maintainability | Simplicity, naming, no premature abstraction |
| Scope adherence | No unrelated changes |
| Documentation correctness | Required documentation updated and accurate (where relevant) |

- `N/A` is never scored as 0 and never counted as a success.
- Which criteria are `N/A` is decided in the task definition before any run, so compared runs share the same rubric coverage.
- If an aggregate score is reported, it states its denominator (for example "9 of 12 across 6 applicable criteria"), and aggregates are compared only between runs with the same applicable criteria.

A failed or partial task is never reported as a successful optimization because it consumed fewer resources.

## 7. Experiment lifecycle

1. **Select** a representative task and document it with the [task template](TASK_TEMPLATE.md).
2. **Freeze** acceptance criteria, required checks, rubric applicability, run limits and stop conditions before any run.
3. **Record** the repository commit and effective configuration ([Baseline configuration §4](BASELINE_CONFIGURATION.md#4-inspection-procedure)).
4. **Prepare** an isolated starting state (fresh worktree or clean checkout at the starting commit).
5. **Execute** the task with the prompt from the task definition.
6. **Record** measurements, approvals, interventions, correction iterations, tools and integrations used, and any external interruption during the run.
7. **Run** the required quality gates (first-pass and final).
8. **Review** implementation quality with the rubric.
9. **Record** results and limitations with the [result template](RESULT_TEMPLATE.md).
10. **Compare** configurations on matched tasks.
11. **Decide** whether to retain, adjust or discard the optimization, and record the decision.

**Failed, aborted, invalid and incomplete runs** follow the rules in [§4.1](#41-task-outcomes). Missing measurements are marked `Not available` or `Not recorded`, and the comparison states which metrics could not be compared.

## 8. Integration with the roadmap

- **Stage 0:** this protocol and the minimal `CLAUDE.md` establish Track B. No benchmark has been executed and no measurements exist; Stage 0 documentation work is not retroactively treated as baseline evidence.
- **Early implementation (from Stage 1):** baseline measurements on several representative small tasks.
- **Stages 1–10:** optimizations introduced incrementally after suitable baseline evidence exists, each measured before being kept.
- **Stage 11:** consolidates the controlled comparison, quality gates and final report ([Implementation Roadmap — Stage 11](../IMPLEMENTATION_ROADMAP.md#stage-11--ai-coding-automation-benchmark-14-h-cumulative-2285-h)).
- Approved Track B scope and effort estimates are unchanged.

## 9. Privacy and security

Never published in the repository:

- raw prompts or transcripts that contain private material;
- private engineering documents or planning sources;
- credentials, environment secrets or `.env` contents;
- personal or account-specific configuration, including memory and instruction-file content;
- unsanitized tool results;
- hidden model reasoning.

Raw artifacts stay in `.local/benchmarks/` (git-ignored). Public results contain only sanitized summaries and metrics, reviewed before committing, following [Security §7](../SECURITY.md#7-data-isolation-and-public-demo) and the repository ignore rules.
