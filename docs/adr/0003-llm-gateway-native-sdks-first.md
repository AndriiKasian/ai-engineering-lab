# ADR-0003: Provider-independent LLM Gateway with native SDKs before orchestration frameworks

| Field | Value |
|---|---|
| Decision status | Accepted; **superseded in part by [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) D1/D8** — where budgets and retries are enforced (annotated in Rationale) |
| Document status | Approved (Stage 0, Block 0.3); supersession annotation added in the architecture documentation audit (2026-12-17), decision text unchanged |
| Date | 2026-12-02 |
| Related | [Architecture §9](../ARCHITECTURE.md#9-ai-architecture) · [Tech Stack §5](../TECH_STACK.md#5-llm-and-embeddings) · [Tech Stack §8](../TECH_STACK.md#8-agents-and-mcp) |

## Context

The system uses OpenAI first and Anthropic second, and must compare providers, measure usage and cost, enforce timeouts, retries and budgets, and support structured outputs, tool calls and streaming. A learning objective is to understand LLM integration and agents at the fundamentals level before adopting frameworks. The Project Brief excludes a universal model-routing framework.

## Decision

- All completion calls go through a small, project-owned **LLM Gateway** contract in shared infrastructure; embeddings go through a **separate embedding provider contract**. Only these adapters import provider SDKs.
- Adapters are built on the **official native provider SDKs** first.
- **LangChain and LangGraph** are introduced only after the native baseline (native tool calling and a bounded loop) works, and are kept only where they add measured value.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Call provider SDKs directly from feature modules | Duplicated error handling, usage capture and budget enforcement; provider lock-in throughout the codebase |
| Use LangChain (or similar) as the abstraction from the start | Hides fundamentals the project aims to learn; heavier dependency surface before need is shown |
| Universal model-routing framework or gateway service | Excluded by the Project Brief; unnecessary for two providers |

## Rationale and trade-offs

- A small gateway centralizes normalized errors and usage, timeouts, bounded retries and budgets, which makes provider comparison and cost reporting consistent. *(Superseded in part by [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) D1/D8: the gateway still centralizes normalized errors and usage, timeouts and the deadline, and checks the reserved amount on an execution grant; budget reservation, settlement and retries are performed by the calling application use case. The native-SDK-first decision is unchanged.)*
- Native-first sequencing makes the later framework comparison meaningful and keeps critical behavior explainable.
- Trade-offs: the project maintains its own thin abstraction; some provider-specific features may need explicit extension points. Frameworks may duplicate some gateway responsibilities; their adoption must not bypass gateway usage capture or budget checks.

## Consequences

- Every invocation records model ID, parameters, prompt version, tokens, latency, success and estimated cost.
- Provider or model fallback is never silent: it must be explicitly permitted by configuration, satisfy the data-handling policy, pass authorization, policy and budget checks, and record the actual provider and model in usage and evaluation metadata ([Architecture §11.2](../ARCHITECTURE.md#112-principal-failure-scenarios)). Fallback itself is not required.
- Deterministic tests replace the gateway adapters with scripted fakes; real-provider checks run separately and are bounded.
- Exact model IDs and SDK versions are verified at implementation time.

## Related documentation

[Architecture §9.1](../ARCHITECTURE.md#91-components-and-boundaries) · [Architecture §9.2](../ARCHITECTURE.md#92-approved-implementation-progression) · [Engineering Standards §5](../ENGINEERING_STANDARDS.md#5-ai-engineering-standards)
