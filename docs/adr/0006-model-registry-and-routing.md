# ADR-0006: Project-owned Model Registry and Model Router in front of the LLM Gateway

| Field | Value |
|---|---|
| Decision status | Accepted; **superseded in part by [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) D1/D8** — the LLM Gateway's budget reservation, reconciliation and retry responsibilities (annotated below) |
| Document status | Approved; supersession annotations added in the architecture documentation audit (2026-12-17), decision text unchanged |
| Date | 2026-12-05 (proposed and accepted with clarifications in the same review) |
| Related | [Architecture §9.5](../ARCHITECTURE.md#95-model-selection-and-routing) · [Architecture §11.2](../ARCHITECTURE.md#112-principal-failure-scenarios) · [Architecture §11.3](../ARCHITECTURE.md#113-usage-quotas-and-security-audit) · [Project Brief §5.11](../PROJECT_BRIEF.md#511-model-selection-and-routing) · [ADR-0003](0003-llm-gateway-native-sdks-first.md) · [Security](../SECURITY.md) |

## Context

On 2026-12-05 the developer approved Automatic Model Routing as mandatory P0 scope ([Project Brief §5.11](../PROJECT_BRIEF.md#511-model-selection-and-routing)): a provider-independent Model Registry, manual model selection, automatic rule-based routing, budget-aware routing, bounded escalation, token and cost accounting, cross-model evaluation, LLM-based and evaluation-driven routing as comparative experiments, and multi-model agent orchestration. Advanced adaptive routing is P1.

Approved constraints that shape the design:

- model selection policy stays separate from provider-specific execution adapters;
- OpenAI and Anthropic are supported without hardcoding the architecture to either;
- routing, escalation, retry and technical fallback are distinct behaviors;
- automatic routing is an explicitly selected or authorized policy and never silently overrides a manually selected model; no silent provider or model fallback ([Architecture §11.2](../ARCHITECTURE.md#112-principal-failure-scenarios));
- allowed models, provider and data-handling policies, capabilities, context limits, authorization and budgets are enforced before execution; routing, escalation and agent iterations are bounded;
- every model call is accounted, including classification, validation, retry and escalation calls, with requested and actual model, routing reason, tokens, estimated cost and latency.

[ADR-0003](0003-llm-gateway-native-sdks-first.md) places all completion calls behind a small project-owned LLM Gateway and excludes a universal model-routing framework or gateway service. It does not say where model selection policy lives.

## Decision

Three collaborating components in the shared `llm` infrastructure; domain modules own their task-level choices:

| Component | Responsibility | Does not |
|---|---|---|
| **Model Registry** | Provider-independent catalog: logical model identifiers mapped to provider and provider model ID, capabilities (structured output, tool calling, streaming, …), context and output limits, data-handling classification, and versioned, dated pricing used for cost estimates | Call providers; decide which model a request uses |
| **Model Router** | Resolves a model for one call from the request's selection mode (manual or an authorized automatic policy), the task profile supplied by the calling use case and the registry; evaluates model eligibility (allowlist, provider and data handling, capabilities, context limit) and remaining budget, and returns a decision with requested model, selected model, policy and reason, or a typed refusal; bounds escalation steps | Execute calls; retry; fall back silently; read provider SDKs; authorize spending (a decision alone does not) |
| **LLM Gateway** ([ADR-0003](0003-llm-gateway-native-sdks-first.md)) | Executes one decided call through the provider adapter; immediately before each provider invocation revalidates the selected model and the mandatory execution policies and obtains an atomic budget reservation, which it reconciles with actual usage afterwards; timeouts and bounded, accounted retries of the **same** model; normalized errors and usage (requested and actual model, routing reason, tokens, estimated cost, latency) | Choose or switch to a different model or provider; own authorization, quota or other business policy |

> **Superseded in part by [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) D1 and D8 (accepted 2026-12-15; implemented in Blocks 3.3–3.6).** These parts of the LLM Gateway row above no longer apply:
>
> - "obtains an atomic budget reservation, which it reconciles with actual usage afterwards";
> - "bounded, accounted retries of the **same** model".
>
> The calling application use case (Conversations) now does this work:
>
> 1. checks authorization, quota and budget through Identity's public contracts;
> 2. reserves the budget and claims the attempt;
> 3. issues an immutable, single-use execution grant;
> 4. retries only after established non-execution, as a new attempt;
> 5. settles the reservation.
>
> The gateway revalidates the grant without importing domain modules, executes one attempt and never retries. The following stay in force:
>
> - the three components;
> - the separation of selection policy from execution;
> - the distinct routing, escalation, retry and fallback behaviours;
> - no silent switching;
> - mandatory enforcement and reservation before every paid invocation.

### Mandatory policy enforcement

- The router evaluates model eligibility and remaining budget when it selects a model; the gateway revalidates the selected model and the mandatory execution policies immediately before **each** provider invocation, including retries.
- Authorization and quota policy remain owned by Identity and the owning application modules. The gateway enforces them through those modules' contracts; it does not own business policy. *(Superseded in part by ADR-0009 D1: the application use case enforces them through those contracts before it issues the execution grant; the gateway checks the grant and imports no domain module.)*
- Every paid invocation requires an atomic budget reservation before the call and reconciliation with actual usage afterwards. A routing decision alone does not authorize spending, and concurrent requests cannot bypass budget admission.
- Direct or manual model selection is subject to the same mandatory enforcement; it bypasses only automatic selection, never policy.

### Selection, escalation, retry and fallback

- **Manual selection** is executed as selected or refused, never silently replaced. **Automatic routing** applies only when the request explicitly selects an authorized routing policy.
- **Retry** repeats the same model; it is bounded and accounted. *(Superseded in part by ADR-0009 D8: for provider calls the application, not the gateway, retries, and only after established non-execution, each retry being a new, separately reserved and accounted attempt.)*
- **Escalation** is a new, bounded and separately accounted routing decision within the same policy.
- **Technical fallback** to another model or provider happens only when explicitly configured and authorized, and requires a new routing decision and policy enforcement; it is recorded as such. The gateway never switches models or providers on its own (no silent fallback).

### Routing strategies

- Rule-based routing and baseline budget-aware routing are established in Stage 3; Stage 6 extends routing and budgets to RAG workloads; Stage 7 adds per-task selection and bounded escalation for agents; LLM-based and evaluation-driven routing are comparative experiments in Stage 8.
- An **LLM-based classifier is itself a model invocation.** It executes through the LLM Gateway with an explicitly configured and authorized classifier model; it never invokes the automatic routing strategy recursively; it is subject to the same authorization, provider and data-handling, capability and budget constraints; its tokens, estimated cost and latency are accounted; its output is schema-validated and restricted to allowlisted candidates. Its output cannot override deterministic policy enforcement, and model-reported confidence is not evidence of answer quality.
- Strategies are compared on measured quality, task success, latency, tokens, cost and reliability through the evaluation runner; a strategy is kept only where measurements justify it.

### Provider data handling

- The retention, training and data-handling policies of both providers are verified before private project data is sent to either. Routing, classification, escalation, retry and fallback never bypass the resulting restrictions.

No further architectural components are introduced; concrete mechanisms (for example how reservations are stored and made atomic) are designed in the stage that implements them.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Model choice inside the LLM Gateway | Mixes policy with provider execution; makes routing experiments and policy tests depend on adapters |
| Model choice inside each domain module | Duplicates policy enforcement and accounting; policy checks could be skipped |
| Universal model-routing framework or third-party routing service | Excluded by the Project Brief and ADR-0003; hides the behavior the project must learn and verify; adds a data-handling boundary |

## Rationale and trade-offs

- **Expected** benefits (not yet measured): policy is testable without providers; a single place enforces constraints and records decisions; providers are added through registry entries and adapters.
- Trade-offs: one more project-owned abstraction; registry pricing goes stale and must be versioned and dated; a two-step check (router decision, gateway revalidation) duplicates some validation deliberately; budget reservation adds a write before every paid call and needs reconciliation when actual usage differs or a call fails.

## Consequences

- Stage 3 introduces the gateway contract, the OpenAI and Anthropic adapters, the registry, the router with manual selection, rule-based and baseline budget-aware routing, mandatory pre-invocation enforcement with budget reservation and reconciliation, and the extended usage record; later stages add strategies without changing the separation.
- Registry contents (model IDs, capabilities, limits, prices) are verified at implementation and dated; estimated and provider-reported costs remain distinguished.
- Security threats T30–T32 ([Security §8](../SECURITY.md#8-threats-controls-and-verification)) apply from Stage 3.
- This ADR does not change ADR-0003; it refines where selection policy lives and what the gateway enforces before each invocation. ADR-0003's "OpenAI first, Anthropic second" order is kept; only the Anthropic adapter's stage moved (Stage 8 → Stage 3, [Implementation Roadmap §1.1](../IMPLEMENTATION_ROADMAP.md#11-revision-2026-12-05-automatic-model-routing)).

## Related documentation

[Architecture](../ARCHITECTURE.md) · [Project Brief](../PROJECT_BRIEF.md) · [Implementation Roadmap](../IMPLEMENTATION_ROADMAP.md) · [Security](../SECURITY.md) · [Engineering Standards §5](../ENGINEERING_STANDARDS.md#5-ai-engineering-standards)
