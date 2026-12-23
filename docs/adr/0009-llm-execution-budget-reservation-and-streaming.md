# ADR-0009: LLM execution, budget reservation and streaming runs

| Field | Value |
|---|---|
| Decision status | Accepted (2026-12-15, Block 3.1 closure) |
| Document status | Accepted by the developer at Block 3.1 closure (2026-12-15), with the final refinements incorporated below. Provider accounts were configured and credentials verified by Models API listing only; actual inference is verified in Block 3.6. Items marked **proposed** describe mechanisms whose details are confirmed in the implementing block; the decisions themselves are accepted. Implementation notes and the Block 3.6 implementation record (I1–I14) record what was built; the D14 cancellation clarification and records I12–I14 were added in the architecture documentation audit (2026-12-17) without changing a decision. This ADR supersedes in part [ADR-0003](0003-llm-gateway-native-sdks-first.md) and [ADR-0006](0006-model-registry-and-routing.md) (gateway budget reservation, reconciliation and retries; D1, D8) |
| Date | 2026-12-15 |
| Related | [ADR-0003](0003-llm-gateway-native-sdks-first.md) · [ADR-0006](0006-model-registry-and-routing.md) · [ADR-0008](0008-auth0-managed-identity-provider.md) · [Architecture §6.3–6.5](../ARCHITECTURE.md#63-sse-event-contracts-approved-event-set), [§9.5](../ARCHITECTURE.md#95-model-selection-and-routing), [§11.3](../ARCHITECTURE.md#113-usage-quotas-and-security-audit) · [Security T05, T18–T20, T24, T30–T32](../SECURITY.md#8-threats-controls-and-verification) · [Tech Stack §5](../TECH_STACK.md#5-llm-and-embeddings) |

## Context

Stage 3 delivers the LLM Gateway, the OpenAI and Anthropic adapters, the Model Registry, the Model Router (manual, rule-based and budget-aware), mandatory policy enforcement, atomic budget reservation and reconciliation, token and cost accounting, persisted conversations, SSE streaming with cancellation and the LLM-only Workspace ([Implementation Roadmap, Stage 3](../IMPLEMENTATION_ROADMAP.md#stage-3--llm-engineering-24-h-cumulative-58-h--m1)). ADR-0003 fixes native SDKs behind a gateway. ADR-0006 separates selection policy from provider execution and forbids silent fallback. [Architecture §6.4](../ARCHITECTURE.md#64-streaming-lifecycle-cancellation-and-errors) and §13 deferred the streaming, cancellation and reservation mechanisms to "before Stage 3 implementation". This ADR makes those decisions.

Constraints:

- The import contract `process-layers` places `app.infrastructure` below `app.modules`. The `llm` infrastructure therefore cannot import Identity, Telemetry policy or Conversations.
- No external call runs inside a database transaction (Architecture §4.7).
- The existing quota counters (Block 2.6) only increment. They cannot hold a monetary reservation that must later be released.
- There is no background-job platform before Stage 4.

### Provider evidence (official sources, read 2026-12-15)

Public documentation facts only. Account-specific settings are listed separately in [Project Status](../PROJECT_STATUS.md#block-31--provider-verification--llm-execution-design). Prices and model IDs change, so each registry price set records its own verification date (D2).

Most of these facts were read through a fetching agent that returned partial or summarised page text for the larger pages (the Messages reference, the streaming-events reference, the structured-outputs guides). Facts marked *(summary)* must be re-checked against the page, or through the SDK types, in the block that implements them.

**Anthropic** (Claude API):

- **Sources:**
  - [Models overview](https://platform.claude.com/docs/en/about-claude/models/overview)
  - [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
  - [Errors](https://platform.claude.com/docs/en/api/errors)
  - [Rate limits](https://platform.claude.com/docs/en/api/rate-limits)
  - [Streaming](https://platform.claude.com/docs/en/build-with-claude/streaming)
  - [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
  - [Messages API](https://platform.claude.com/docs/en/api/messages)
  - [API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
  - [Commercial Terms](https://www.anthropic.com/legal/commercial-terms)
  - Privacy Center articles on [training](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training) and [retention](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)
- **Models:** `claude-haiku-5-5` and `claude-sonnet-5-5` are current. "Every Claude model ID is a pinned snapshot." Both have a 1M-token context window, a maximum output of 128K tokens and adaptive thinking. The Models API reports Sonnet 5.5 as not accepting `thinking: {type: "disabled"}`. Whether Haiku 5.5 accepts disabled thinking is not stated (to check through the Models API in Block 3.2).
- **Prices (USD per million tokens):**

  | Model | Input | Output | 5-min cache write | 1-h cache write | Cache read |
  |---|---:|---:|---:|---:|---:|
  | Haiku 5.5, prompts ≤ 100,000 tokens | 0.10 | 0.50 | 0.125 | 0.20 | 0.01 |
  | Haiku 5.5, prompts > 100,000 tokens | 0.50 | 2.50 | 0.625 | 1 | 0.05 |
  | Sonnet 5.5 | 2 | 10 | 2.50 | 4 | 0.10 |

  - Haiku 5.5's prompt length includes cache reads and writes.
  - Other models have no prompt-length tier.
  - `inference_geo: "us"` multiplies all prices by 1.1.
  - Batch and fast mode carry their own prices and are not used.
  - The pricing page does not state how thinking tokens are billed. The usage reference *(summary)* calls `output_tokens` "the inclusive, authoritative total used for billing" and reports `output_tokens_details.thinking_tokens`.
- **Usage fields** *(summary)*:
  - `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`;
  - a `cache_creation` breakdown into 5-minute and 1-hour writes;
  - `service_tier`, `speed`, `inference_geo`.
  - Total input is the sum of the three input fields (they are separate, not nested).
  - In streams, `message_start` carries the initial usage and `message_delta` usage is **cumulative**.
- **Prompt caching:** active only when the request contains `cache_control`. Nothing is cached automatically.
- **Streaming:**
  - **Event order:** `message_start` → per content block `content_block_start` / `content_block_delta` / `content_block_stop` → `message_delta` (stop reason, usage) → `message_stop`, with `ping` events at any point.
  - **Errors after HTTP 200:** they can arrive as an `error` event.
  - **Server closes mid-stream:** the stream "ends with no error". The client must check that `message_stop` arrived.
- **Stop reasons** *(summary)*: `end_turn`, `max_tokens`, `stop_sequence`, `tool_use`, `pause_turn`, `refusal` (with `stop_details`), `model_context_window_exceeded`.
- **Structured outputs:**
  - **Parameter:** `output_config.format` with a JSON schema.
  - **Status:** generally available for the selected models.
  - **Schema limits:** no recursion, `oneOf` or length constraints *(summary)*.
  - **No guarantee:** compliance holds "in most cases"; a refusal or a `max_tokens` stop can produce non-conforming output.
- **Errors:**
  - `400 invalid_request_error`, also returned when a user-set spend limit is reached.
  - `401`, `402 billing_error`, `403`, `404`, `413`.
  - `429 rate_limit_error`: rate limits, ramp limits, and the tier spend cap (`enforced_spend_limit_reached`, with no `retry-after`).
  - `500 api_error`, `504 timeout_error`, `529 overloaded_error`.
  - **Not stated:** whether a 429 or 529 request was processed or billed.
  - **SDK behaviour:** retries 408, 409, 429 and 5xx by default, honouring `retry-after` and `x-should-retry`.
- **Request ID:** the `request-id` response header, and `request_id` in error bodies.
- **Rate-limit headers:** `retry-after` (not on every 429) and `anthropic-ratelimit-*`.
- **Spend:**
  - **Tier spend cap:** monthly. Reaching it pauses usage until the next month, which is a hard block.
  - **User-set spend limit:** reaching it returns `400`.
  - **Workspaces:** workspace rate and spend limits exist. Workspace spend-limit behaviour is recorded in the re-verification below.
- **Data handling:**
  - **Training:** Anthropic "may not train models on Customer Content from Services". API data is not used for training "unless you have an agreement with us that states otherwise".
  - **Retention:** API inputs and outputs are deleted within 30 days. Exceptions: Files API and batch storage, Usage-Policy-flagged content (up to 2 years), and legal requirements.
  - **ZDR:** an organization-level arrangement through sales; Messages API and structured outputs are eligible.
  - **No storage switch:** the Messages API has no response-storage parameter.

**OpenAI** (API Platform; `platform.openai.com/docs` redirects to `developers.openai.com/api/docs`):

- **Sources:**
  - [Models](https://developers.openai.com/api/docs/models), including the [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) page
  - [Pricing](https://developers.openai.com/api/docs/pricing)
  - [Migrate to Responses](https://developers.openai.com/api/docs/guides/migrate-to-responses)
  - [Streaming responses](https://developers.openai.com/api/docs/guides/streaming-responses)
  - [Structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
  - [Error codes](https://developers.openai.com/api/docs/guides/error-codes)
  - [Rate limits](https://developers.openai.com/api/docs/guides/rate-limits)
  - [Prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching)
  - [Reasoning](https://developers.openai.com/api/docs/guides/reasoning)
  - [Background mode](https://developers.openai.com/api/docs/guides/background)
  - [Data controls](https://developers.openai.com/api/docs/guides/your-data)
  - [Spend limits](https://developers.openai.com/api/docs/guides/spend-limits.md)
  - [API keys](https://developers.openai.com/api/docs/guides/api-keys.md)
  - [Role-based access](https://developers.openai.com/api/docs/guides/rbac.md)
  - [Enterprise privacy](https://openai.com/enterprise-privacy/)
- **API surface:** "Responses is recommended for all new projects". Chat Completions remains supported.
- **Models:**
  - `gpt-6-luna` (cost-efficient; reasoning effort `none`–`max`, default `medium`) and `gpt-6.2-sol` (balanced; effort `low`–`max`, no `none` listed).
  - Both have a 1.05M-token context window, at most 922K input tokens and 128K maximum output.
  - Both support streaming, structured outputs and function calling on the Responses API (Sol confirmed on its model page in the re-verification below).
- **Prices (USD per million tokens, standard tier):**

  | Model | Input | Cached input | Output | Cache write (30 min) | Requests above 272K input tokens |
  |---|---:|---:|---:|---:|---|
  | `gpt-6-luna` | 0.10 | 0.01 | 0.50 | 0.125 | 0.20 / 0.02 / 0.75 |
  | `gpt-6.2-sol` | 2.00 | 0.10 | 10.00 | 2.50 | 4.00 / 0.20 / 15.00 |

  - The long-context rate applies to the whole request.
  - Batch, Flex, Fast, background and regional prices are separate and not used.
  - Reasoning tokens "are billed as output tokens".
- **Usage fields:**
  - `input_tokens` with `input_tokens_details.cached_tokens`;
  - `output_tokens` with `output_tokens_details.reasoning_tokens`;
  - `total_tokens`.
  - Reasoning tokens are inside `output_tokens`.
  - Cached tokens and cache writes are inside `input_tokens` *(summary)*. **Resolved in Block 3.3:** cache writes are `input_tokens_details.cache_write_tokens`, broken down into `cache_write_tokens_details.ttl_30m_tokens` and `ttl_12h_tokens` (SDK 3.66.0 types; prompt-caching guide).
- **Prompt caching:** "enabled by default for supported models". For GPT-5.6 and later, a request without explicit breakpoints uses no caching and creates no cache writes. Which models the GPT-5.6-and-later rule covers is inferred from the model generation, to confirm in Block 3.3.
- **Reasoning:** `max_output_tokens` includes reasoning tokens. Reaching it yields status `incomplete` (`max_output_tokens`), possibly before any visible text.
- **Streaming:**
  - **Events:** `response.created`, `response.output_text.delta`, `response.refusal.delta`, `response.completed`, `response.incomplete`, `response.failed`, `error`, plus output-item events.
  - **Text is provisional:** OpenAI says to "keep streamed text provisional until you receive `response.completed`".
  - **Unfinished streams:** the iterator can end without an exception on an unfinished response.
  - **Usage placement:** **resolved in Block 3.3** from the SDK 3.66.0 event types: usage is only in the `response` object of the terminal `response.completed`, `response.incomplete` and `response.failed` events; `error` events carry none. The streaming guide does not state it.
- **Structured outputs:**
  - **Parameter:** `text.format` with `json_schema` and `strict: true`.
  - **Schema rules:** every field is required and `additionalProperties: false` *(summary)*.
  - **Refusals:** arrive as a separate content part.
- **Errors:**
  - `401`, `403`;
  - `429`: `rate_limit_exceeded`, `slow_down`, `insufficient_quota`, `credit_balance_exhausted`, `*_spend_limit_exceeded`, `organization_usage_limit_exceeded`;
  - `500`, `503` (`server_is_overloaded`).
  - **Not stated:** whether a 429 request was processed. OpenAI notes that "each unsuccessful request can count toward your per-minute limit".
  - **SDK retries:** 2 by default.
  - **After output has been consumed:** "don't automatically replay a request".
- **Request ID:** `x-request-id` ("if available").
- **Rate-limit headers:** `Retry-After` (when present) and `x-ratelimit-*`.
- **Response storage:**
  - "Responses are stored by default"; `store: false` disables it.
  - Stored application state is kept for 30 days.
  - Abuse-monitoring logs are kept up to 30 days whatever `store` is set to.
  - Background mode stores data for about 10 minutes even with `store: false`.
  - ZDR and Modified Abuse Monitoring require OpenAI approval. `store: false` is **not** zero data retention.
- **Cancellation:** a synchronous response is cancelled by closing the connection. Whether that stops generation or billing is **not stated**.
- **Training:** API data is not used for training "unless you explicitly opt in".
- **Spend:**
  - **Spend alerts:** "do not enforce a cap".
  - **Hard spend limits:** can be set per organization, project or key. They return `429` but are "not instantaneous", so recorded spend can slightly exceed the limit.
  - **Usage-tier limits:** monthly limits also apply.
- **Keys and projects:** project-scoped service-account keys. Rate and spend limits can be set per project.

Neither provider documents that closing a stream stops remote execution or billing, or that any error response guarantees the request was not billed.

### Re-verification after account configuration (2026-12-15)

The pages below were re-read on 2026-12-15 after the developer configured the accounts. The account settings themselves are recorded in [Project Status](../PROJECT_STATUS.md#block-31--provider-verification--llm-execution-design) as developer-reported and are not validated by any API call.

**Sources (HTTP 200):**

- OpenAI:
  - model pages for [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) and [GPT-6.2 Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol);
  - [Pricing](https://developers.openai.com/api/docs/pricing);
  - [Spend limits](https://developers.openai.com/api/docs/guides/spend-limits.md);
  - [Rate limits](https://developers.openai.com/api/docs/guides/rate-limits).
- Anthropic:
  - [Models overview](https://platform.claude.com/docs/en/about-claude/models/overview);
  - [Pricing](https://platform.claude.com/docs/en/about-claude/pricing);
  - [Workspaces](https://platform.claude.com/docs/en/manage-claude/workspaces);
  - [Data residency](https://platform.claude.com/docs/en/manage-claude/data-residency);
  - [Rate limits](https://platform.claude.com/docs/en/api/rate-limits);
  - [API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention), read in part;
  - the Help Center article on [workspaces](https://support.claude.com/en/articles/9796807-create-and-manage-workspaces-in-the-claude-console).

**Confirmed unchanged:**

- Model IDs: `gpt-6-luna`, `gpt-6.2-sol`, `claude-haiku-5-5`, `claude-sonnet-5-5`.
- Context windows and maximum output.
- Standard prices and long-context tiers, as in the tables above.

**New or corrected facts:**

| Topic | Finding |
|---|---|
| OpenAI snapshots | Each model page lists only the plain ID as "Default snapshot". No dated snapshot is listed, and whether the plain ID can move is not stated. Each registry price set therefore keeps its own verification date (D2). |
| OpenAI `gpt-6.2-sol` | Streaming, structured outputs and function calling are supported on Responses and Chat Completions. "The API rejects requests that set reasoning effort to `none`." Its effort list and default are not shown on its page. The [models catalog](https://developers.openai.com/api/docs/models) lists `low`, `medium`, `high`, `xhigh` and `max` (Block 3.2). The default is not documented. |
| OpenAI knowledge cutoffs | Luna: 2026-05-18. Sol: 2026-06-01. |
| OpenAI regional processing | Regional processing adds a 10% premium for models released on or after 2026-03-05. It is not used (D19). |
| OpenAI spend limits | A reached project limit returns `429` `project_spend_limit_exceeded`. Enforcement "is not instantaneous". The limit "resets with the next monthly cycle"; the reset time zone is not stated. Spend alerts send a notification while "API traffic continues". |
| OpenAI allowed models | Projects have model permissions. The error for a model that is not allowed in the project is not documented: `model_not_found` is named only for a missing model. |
| Anthropic thinking | Default effort is `medium` for Haiku 5.5 and `high` for Sonnet 5.5. Manual `budget_tokens` thinking is not accepted on later models. Effort is set at `output_config.effort` (`low`, `medium`, `high`, `xhigh`, `max`), and thinking counts toward `max_tokens`. **Resolved in Block 3.2:** Haiku 5.5 accepts `thinking: {"type": "disabled"}` "at `high` effort or below" and returns `400` at `xhigh` or `max`; thinking is on by default ([effort](https://platform.claude.com/docs/en/build-with-claude/effort)). Sonnet 5.5 cannot disable thinking; `between_tools` exists for tool flows. |
| Anthropic knowledge cutoff | June 2026 for both models. |
| Anthropic workspace spend limits | Set per workspace as a monthly limit. It must be lower than the organization limit and "can't raise" it, and it defaults to the organization limit. It is not available for the Default Workspace. When reached, requests return `400` `invalid_request_error` ("You have reached your specified workspace API usage limits"). The tier spend cap remains `429` `enforced_spend_limit_reached`. Email notifications are described with no enforcement and are treated as advisory. |
| Anthropic geography | Workspace geo controls "where data is stored at rest and where endpoint processing … occurs". Only `us` is offered, and it cannot be changed after creation. `inference_geo` (`global` default, or `us`) controls where inference runs; `global` means inference "may run in any available geography". `us` costs 1.1× on every token category; `global` uses standard prices. A workspace can restrict the allowed values, and a disallowed value returns `400`. |
| Anthropic retention (resolved) | The [API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) page states a design principle: "Conversation content (your prompts and Claude's outputs) is not retained by default; the exception is Covered Models, which require 30-day retention." The [Privacy Center](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data) states the operative rule for API users: "we automatically delete inputs and outputs on our backend within 30 days of receipt or generation". The exceptions are user-controlled storage such as the Files API, an agreed ZDR, Usage-Policy enforcement (flagged content up to 2 years) and legal requirements. The Console "Standard data retention (30-day retention)" option is a per-workspace setting, documented for organizations with a Legacy ZDR arrangement (for Covered Models). The retention page was readable verbatim only in part, so the project keeps the conservative assumption of retention up to 30 days. Covered Models stay excluded. |
| Models API | OpenAI: `GET https://api.openai.com/v1/models` with `Authorization: Bearer`; no pagination parameters documented. Anthropic: `GET https://api.anthropic.com/v1/models` with `Authorization: Bearer` (`x-api-key` is a "Legacy fallback") and a required `anthropic-version` (documented example `2026-10-21`); `limit` defaults to 20, maximum 1000; cursors `after_id` / `before_id`; `has_more`; active and deprecated models by default. |
| Not documented on the pages read | Whether models-listing requests are billed (both providers). The error returned when Anthropic prepaid credit reaches zero. The Anthropic "user feedback" setting. |

**Credential verification (2026-12-15, developer-authorized, two requests in total).** One Models API request per provider was sent with the stored credentials (never printed), no redirects, no retries and bounded timeouts.

- **Results:**
  - Both returned `200`, and authentication was accepted.
  - The OpenAI listing (unpaginated) contains `gpt-6-luna` and `gpt-6.2-sol`.
  - The Anthropic listing (`has_more: false`, complete) contains `claude-haiku-5-5` and `claude-sonnet-5-5`.
- **Not established:** that inference, streaming, structured output or billing works. Every catalog entry keeps `execution_enabled: false` until the controlled inference verification in Block 3.6.
- **Account settings:** the developer-confirmed account settings and the separated verification levels are recorded in [Project Status](../PROJECT_STATUS.md#block-31--provider-verification--llm-execution-design).

## Decision

**The application layer coordinates; Identity decides money; the gateway executes only what it is handed.** Every provider attempt runs under an *execution grant*: an immutable value created by the Conversations use case only after Identity has committed a budget reservation for exactly that attempt. The gateway refuses any attempt whose grant does not match the registry and the reservation amount. Runs are persisted state machines with conditional transitions. A run streams over a `POST` SSE response in the request task, and is recovered through its persisted status, not by event replay.

### D1 — Ownership and interfaces (accepted)

| Owner | Owns |
|---|---|
| Conversations module (new) | Application orchestration (admission, attempts, finalization); conversations, messages, prompts, chat runs and attempts; the SSE endpoint |
| Identity | Quota and monetary budget policies and the budget ledger. Its public contract: `reserve_budget`, `settle_reservation`, `release_reservation`, `recover_reservation`, and a remaining-budget snapshot read |
| Telemetry | Usage records (insert-only for the runtime role, like `security_audit_events`) and bounded `budget.exceeded` audit records |
| `app/infrastructure/llm/` | Model Registry, routing mechanisms, LLM Gateway and provider adapters. It decides no user-specific quota or budget |
| Application-level authorization (Conversations, using Identity's principal) | Which routing policies and models a principal may use. This is expressed as registry allowlists by principal kind, evaluated by the use case |

**Execution grant.** The narrow contract that binds an attempt to the approved model, its execution parameters and a valid reservation. **Fields** (proposed in Block 3.1; implemented as `ExecutionGrant` in `app/infrastructure/llm/contracts.py`, which also carries the registry model key and the claim time):
- `attempt_id`, `reservation_id`, `reserved_micro_usd`;
- `provider`, `model_id`, registry and pricing version;
- `max_output_tokens`, `estimated_input_tokens`, reasoning or effort setting, optional structured-output schema reference;
- timeout values and absolute deadline;
- principal kind and data class.

It is created only in the Conversations admission use case after the reservation transaction commits.

**Gateway revalidation before each provider request (pure, no database access):**
- the model is enabled in the registry, matches the grant and allows the grant's principal kind and data class;
- the parameters are within registry limits;
- the context check passes (D5);
- the deadline has not passed;
- the registry's worst-case cost for the grant's parameters does not exceed `reserved_micro_usd`.

**Single-use execution (accepted refinement).** An immutable object does not by itself prevent replay or a second provider execution, so single use is enforced at the attempt level:

- **One reservation per attempt:** each attempt row has exactly one reservation, with a unique constraint on the attempt.
- **Attempt states:** `authorized → executing → finished`.
- **Claim before every provider request:** the use case claims the attempt with a short, separate transaction: `UPDATE … SET state = 'executing', claimed_at = now() WHERE id = :attempt_id AND state = 'authorized' AND deadline_at > now()`.
  - **If exactly one row changes:** the grant is built from the claimed row.
  - **If no row changes:** the attempt was already used, finished, recovered or expired. The use case refuses it, and no provider request is made.
- **Grant contents:** the grant carries the attempt ID and the claim timestamp.
- **Second, in-process guard:** the gateway records the attempt IDs it has executed and refuses a second execution of the same grant within the process.
- **Which guard is authoritative:** the database claim, because it also holds across processes.
- **No retry by re-execution:** a retried attempt is a new attempt row with its own reservation and claim. An attempt is never executed twice.

The gateway imports nothing from `app.modules`. Usage leaves the gateway as a normalized result that the use case passes to Telemetry and Identity. No new module, event bus or generic policy framework is introduced.

**Implementation note (Block 3.3, accepted 2026-12-15):** the contract, the pure revalidation and the in-process single-use guard are in `app/infrastructure/llm/contracts.py` and `gateway.py`; the OpenAI adapter is in `openai_adapter.py` ([Project Status](../PROJECT_STATUS.md#block-33--llm-gateway--openai-adapter)). The grant's data class is `private` (requires `private_data_approved`) or `demo`, each bound to its principal kind. Provider failures end the stream with a failed outcome carrying a safe code, the usage basis (`provider_reported` or `missing`) and the execution evidence (`not_sent` only for a connection-establishment failure).

**Implementation note (Block 3.4, accepted 2026-12-15):** the Anthropic adapter (`anthropic_adapter.py`) implements the same `ProviderAdapter` contract. Usage merges `message_start` with the cumulative `message_delta` and is `provider_reported` only at `message_stop`; earlier usage is `partial`, which settles like missing usage (D7). The gateway fixes the absolute deadline when the stream is created, keeps the in-process guard only until each attempt's deadline, and contains any exception that escapes an adapter. SDK facts confirmed from the 2.18.0 types (previously *(summary)*): the usage fields and `cache_creation` breakdown, the stop reasons, `output_config.effort` and `output_config.format`, `thinking` `adaptive` / `disabled`, `inference_geo` and `service_tier`; `anthropic-version` `2026-10-21`; the key is sent as `Authorization: Bearer`. Runtime behaviour, including thinking within `max_tokens`, is verified in Block 3.6 ([Project Status](../PROJECT_STATUS.md#block-34--anthropic-adapter--normalization-parity)).

### D2–D5 — Registry, pricing, money and token estimation (accepted; mechanisms proposed)

**Implementation note (Block 3.5, accepted 2026-12-16):** `app/infrastructure/llm/accounting.py` implements the cost formulas below on the normalized `TokenUsage` (tier from the total of the four input categories; reasoning inside output; flagged cache usage at the tier's highest input rate; exact sum rounded up once per attempt), the input estimate with the framing allowances (8 tokens per message, 512 per request, both providers), the worst-case estimate for reservations and the attempt cost record with its cost basis (`provider_reported`, `estimated_unconfirmed`, `not_executed`). Final usage flagged `inconsistent_totals`, `unknown_fields` or `unexpected_service_terms` is charged as estimated at the higher of the reserved and calculated amounts, as is any usage reported with `not_sent` evidence (contradictory). The worst-case reservation is conditional on the input estimate, the output cap and standard service terms; anomalies beyond it are overruns under D7 ([Project Status](../PROJECT_STATUS.md#block-35--token--cost-accounting)).

- **Registry:** a typed, repository-versioned static catalog in `app/infrastructure/llm/`, validated at startup (fail fast). **Implemented in Block 3.2** (`registry.py`, `catalog.py`; [Project Status](../PROJECT_STATUS.md#block-32--model-registry--pricing)). The registry is validated when it is built, so it fails fast on first import. The entry parts are kept apart: provider facts, price sets, data handling and application policy. Routing policies were added in Block 3.7 as a separate, versioned table ([R2](#block-37-implementation-record)). Each model entry records:
  - provider and exact model ID;
  - capabilities (streaming, structured output; tool calling recorded as unused in chat);
  - provider context window and maximum output;
  - application caps on input and output;
  - reasoning/thinking behaviour (whether it can be disabled, and the setting used);
  - allowed principal kinds and routing policies;
  - data-handling classification;
  - `private_data_approved` (false until the account verification for that provider is recorded);
  - one or more price sets with `pricing_version`, `effective_from` and `verified_on`.
- **Provider-specific cost formulas (Proposed)** — the formulas avoid double counting:
  - **Anthropic:** `input_tokens × input + cache_creation (5m) × write_5m + cache_creation (1h) × write_1h + cache_read_input_tokens × cache_read + output_tokens × output`. The three input fields are separate, so they are summed. Thinking is inside `output_tokens`. The Haiku 5.5 tier is chosen from the sum of the three input fields (> 100,000).
  - **OpenAI:** `(input_tokens − cached_tokens − cache_write_tokens) × input + cached_tokens × cached_input + cache_write_tokens × cache_write + output_tokens × output`. Cached tokens and cache writes are subsets of `input_tokens`, and reasoning is inside `output_tokens`. The long-context tier applies to the whole request when input exceeds 272,000.
  - **Unknown fields:** an unrecognized usage field, or a cache field reported while caching is disabled, is still priced at the most expensive applicable input rate and flagged. It is never dropped.
- **Money:** persisted as USD integer micro-dollars (`BIGINT`), computed with `Decimal`. **Rounding (Proposed):**
  - reservations round each attempt's worst case up to the next micro-dollar;
  - calculated cost from provider-reported usage rounds up per attempt: the exact `Decimal` sum over all usage categories is rounded **once**. Independently rounded category costs are never summed, since that would inflate a reported cost by up to one micro-USD per extra category. The Block 3.2 helper `cost_micro_usd` prices a single category, rounded up once. Aggregation is implemented and tested in Block 3.5;
  - settlement never rounds down.
- **Kept apart:** these quantities are stored and named separately and never conflated:

  | Quantity | Meaning |
  |---|---|
  | Estimated input tokens | Local estimate before the call |
  | Context safety margin | Headroom kept below the model's context window |
  | Reserved cost | Amount held in the budget for the attempt |
  | Provider-reported usage | Token counts the provider returned |
  | Calculated cost | Cost computed from provider-reported usage |
  | Reconciled (settled) cost | Amount finally charged to the budget |
- **Token estimation for admission (accepted):**
  - **What is counted:** the estimate is the UTF-8 byte length of everything serialized into the provider request that the model reads:
    - the rendered prompt template and system instructions;
    - every history message and the user message;
    - the structured-output schema, serialized as JSON, when one is requested;
    - any other request-level instructions.
  - **Framing overhead:** a per-message framing allowance and a per-request overhead are added. Both are registry constants per provider; initial values are set and justified in Block 3.5: 8 tokens per message (instructions counted as one) and 512 tokens per request for both providers, heuristics checked against reported input in Block 3.6.
  - **Limits:** the provider's own output limit and the application cap both apply, and the smaller one wins.
  - **Why bytes:** for byte-level BPE tokenizers a token covers at least one byte, so bytes usually overestimate tokens. Neither provider publishes the current models' tokenizers, and tiktoken 0.14.0 maps no `gpt-6*` model. The estimate is therefore a **conservative heuristic, not a guaranteed upper bound**. Neither tiktoken counts nor this estimate are exact provider token counts.
  - **When the estimate is wrong:** if provider-reported input exceeds the estimate, the attempt is flagged `estimate_exceeded` and the overrun rules (D6–D7) apply.
  - **Output:** reserved at the grant's `max_output_tokens`, which includes reasoning for OpenAI (verified) and is believed to include thinking for Anthropic (to verify in Block 3.4).
  - **No extra network call:** no token-counting call (Anthropic `count_tokens`) by default. It would add a network round-trip and a failure mode before every admission. It is revisited only if measured estimate errors make budgets impractical.
  - **tiktoken deferred:** tiktoken is not used in Stage 3. Tokenization is revisited when the approved embeddings and RAG scope requires it (Stages 4–6).
- **Context check:** `estimated_input + max_output_tokens ≤ 90% of the provider context window`, and the input is within the application input cap (D11 proposals), which is far below the window. A request that fails either check is refused before any reservation.

### D6–D7 — Budget reservation and reconciliation (accepted; lifecycle proposed)

**Implementation note (Block 3.6, accepted 2026-12-16):** Identity's `budgets` module implements the D1 ledger contract on `budget_windows`, `budget_reservations` and `budget_reservation_scopes`. The material decisions (I1–I11), with their problem, rationale, guarantees, limitations and evidence, are recorded in [Block 3.6 implementation record](#block-36-implementation-record-accepted-2026-12-16).

The ledger is separate from the quota counters and owned by Identity. Two kinds of rows:

- **Window totals:** `(scope, scope_key, window_start)` → `reserved_micro_usd`, `settled_micro_usd`, `overrun_micro_usd`.
- **Reservations:** one per provider attempt, with its scope rows recording the exact windows it was taken from.

**Scopes and limits:**

| Scope | Window | Approved development admission limit |
|---|---|---:|
| `project_global` | UTC day | USD 3.00 |
| `private_user` | UTC day | USD 2.00 |
| `demo_global` | UTC day | USD 0.50 |
| `demo_session` | Session lifetime (one window anchored at session creation) | USD 0.10 |

A private attempt takes `project_global` and `private_user`. A demo attempt takes `project_global`, `demo_global` and `demo_session`. These are configurable development limits, not production defaults and not provider billing guarantees.

**Reservation lifecycle (Proposed):**

| State | Entered by | Counted as |
|---|---|---|
| `reserved` | Admission or attempt transaction | Its full reserved amount, in `reserved` |
| `settled` | Provider-reported usage | Calculated cost, in `settled`, basis `provider_reported` |
| `settled_estimated` | Ambiguous or missing usage, interrupted execution, or stale recovery | Full reserved amount, in `settled`, basis `estimated_unconfirmed` |
| `released` | Only when it is established that the provider did not execute the request and did no billable work (D8) | Nothing |

Allowed transitions:
- `reserved → settled`;
- `reserved → settled_estimated`;
- `reserved → released`;
- `settled_estimated → settled`, when an authoritative usage result arrives later.

Every other transition is refused.

**Rules:**

- **Atomic multi-scope reservation:**
  - **One transaction:** all of an attempt's scopes are reserved in one transaction.
  - **Per scope:** a conditional upsert increments `reserved` only `WHERE reserved + settled + amount ≤ limit`.
  - **If any scope fails:** the whole transaction rolls back and a typed `BudgetExceededError` is raised, carrying the scope and the seconds until its window ends. The first rejection per scope window writes a `budget.exceeded` audit record (the `quota.exceeded` pattern).
- **Fixed lock order:** scope rows are always touched in the order `project_global` → `demo_global` → `private_user` → `demo_session`, then by key. This prevents deadlocks between concurrent reservations.
- **Original-window attribution:** settlement adjusts the windows recorded on the reservation, never "the current window". A reservation made before midnight UTC settles into the previous day.
- **Idempotent settlement:** every transition is a state-conditional `UPDATE … WHERE id = :id AND state = :expected`. Only when exactly one row changes are the window totals adjusted, in the same transaction. A repeated or concurrent settlement changes no row and is a no-op. The row lock taken by the conditional update serializes concurrent settlers.
- **Actual cost above the reservation:**
  - **Settled in full:** the full calculated cost is settled, which can push a window above its limit. The excess is added to `overrun_micro_usd`.
  - **Flagged and surfaced:** the usage record is flagged `cost_exceeded_reservation`, and the run status reports it.
  - **Blocks further spending:** because admission requires `reserved + settled + amount ≤ limit`, an overrun blocks further admission in that window until it ends. It is never forgiven.
- **Missing, incomplete or uncertain usage** — stream cut before final usage, timeout after the request was sent, an error response without documented non-execution, or a process crash. The reservation moves to `settled_estimated` at the full reserved amount, marked estimated and unconfirmed. Partial cumulative usage observed in the stream is recorded but does not lower the charge.
- **Expiry and abandoned execution:**
  - **Expiry time:** each reservation has `expires_at = attempt deadline + 5 minutes`.
  - **Never restores funds:** an expired reservation is never released automatically, because provider execution may have occurred. It keeps counting at its reserved amount.
  - **Recovery:** stale-run recovery (D14) moves it to `settled_estimated` together with its run.
- **Late reconciliation without double counting:** an authoritative usage result arriving after `settled_estimated` (for example a finalization that loses a race with stale recovery):
  1. moves the reservation to `settled`;
  2. adjusts the original windows by the delta `calculated − previously settled`;
  3. records the new basis and the original estimate.

  Applied once, under the same conditional-update rule. Stage 3 has no external usage source (provider usage or cost APIs) for later reconciliation, and adds none.
- **Admission budget versus billing:** these are application admission limits. Concurrent admission never reserves more than the configured available budget. Actual provider charges can exceed an estimate. Overruns are recorded, surfaced and block further unaffordable admission. No absolute provider billing guarantee is claimed. Provider-side hard spend limits (developer configuration) are a separate, coarser, monthly safety layer with documented propagation delays.

### D8 — Timeouts and retries (accepted; classification proposed)

- **SDK retries off:** both SDKs are configured with `max_retries=0`. Only the project retries.
- **Attempt limit:** at most two further same-model attempts after the first. Each is subject to the run's total deadline, the request quota (one quota unit per logical run, not per attempt — **Proposed**) and its own budget reservation, grant, gateway revalidation and usage record.
- **Retry only on established non-execution (accepted):** the only automatically retried failure in Stage 3 is a **connection-establishment failure**: DNS failure, connection refused, connect timeout or TLS handshake failure.
  - **Evidence:** the client transport raised it before any request bytes were sent. This is transport evidence, not an inference from an HTTP status.
  - **Release:** only such an attempt's reservation is `released`.
  - **Uncertain cases:** if the adapter cannot establish from the transport that nothing was sent, the failure is treated as ambiguous.
- **Not automatically retried:**
  - HTTP 429 (rate limit, ramp), 500, 503, 504 and 529: the providers do not document these as non-billable;
  - stream errors after HTTP 200;
  - read timeouts;
  - any failure after the request body was sent.

  These end the attempt and the run as `failed` with a typed, safe code (`provider_rate_limited`, `provider_overloaded`, `provider_error`, `provider_timeout`). Any `Retry-After` value is passed to the client as `retry_after`. The user may submit again, which is a new run. Their reservations are settled as estimated and unconfirmed (D7).
- **Spend-limit and credit-exhausted rejections (accepted refinement):** these are Anthropic `enforced_spend_limit_reached` or a `400` spend-limit message, and OpenAI `*_spend_limit_exceeded`, `credit_balance_exhausted`, `insufficient_quota` and `organization_usage_limit_exceeded`.
  - **Classified, not retried:** they get their own typed code (`provider_spend_blocked`) and are never retried.
  - **Settled conservatively for now:** their reservations are settled estimated and unconfirmed, like other ambiguous outcomes. The providers document usage as paused, but neither documents that the rejected request itself is non-billable, and an HTTP status alone is not enough.
  - **Release later only on evidence:** release becomes allowed only if those non-billable semantics are verified from provider documentation or a recorded account-level observation, and that change is made deliberately in a later block.
- **Never after output:** no retry after any delta has been delivered to the client.
- **Timeouts (Proposed values, configurable):**

  | Timeout | Private | Demo |
  |---|---:|---:|
  | Connect | 5 s | 5 s |
  | First content delta | 60 s | 30 s |
  | Idle between stream events | 30 s | 30 s |
  | Total run deadline | 120 s | 60 s |
- **No silent switching:** no silent model switching, no technical fallback and no Anthropic server-side `fallbacks` parameter.
- **Tenacity:** deferred. A single, bounded connect-retry loop does not justify it, so it is not installed in Stage 3 (D20).

### D9–D10 — Transactions and execution ordering (accepted; details proposed)

**Ordering:**
1. Authenticate and resolve the principal.
2. Validate the request.
3. Load the conversation through an owner-scoped query; another owner's conversation returns `404`.
4. Assemble the prompt and context, and estimate.
5. Router decision. Automatic policies use a lock-free remaining-budget snapshot.
6. **Transaction 1 (admission):** run row (`admitted`), user message, one request-quota unit, attempt 1 row, budget reservation. Commit.
7. Build the execution grant and run gateway revalidation.
8. Provider stream, outside any transaction.
9. **Transaction 2 (finalization):** terminal run transition, assistant message, usage record, settlement. Commit.
10. Emit the terminal event.

**Rules:**

- **Additional attempts:** each further attempt gets its own short transaction: attempt row plus reservation. It never creates a new run or user message.
- **Failed admission:** transaction 1 rolls back completely (quota, reservation, run and message), and a typed refusal is returned before any SSE stream starts.
- **Failed finalization:** retried once in a fresh transaction. If it still fails, the stream ends without a terminal event. The run stays non-terminal until stale recovery settles it as estimated.
- **Concurrent cancellation:** the cancel request sets `cancel_requested_at` only. The terminal outcome is decided by the conditional transition.
- **One authoritative terminal outcome:** every terminal transition is `UPDATE chat_runs SET status = :terminal … WHERE id = :id AND status IN ('admitted', 'streaming')`. Exactly one writer wins. A losing finalizer still performs idempotent settlement (late reconciliation), but writes no assistant message and emits no success event.
- **Terminal events only after commit:** no terminal event is emitted before its transaction commits.

### D11 — Development budgets and demo chat (accepted)

- **Demo chat:** enabled in Stage 3 for local development and verification only. It is not deployed publicly until the later-stage controls are verified (Stage 10).
- **Budgets:** the D6 limits apply.
- **Proposed request quotas and limits** (configurable; see Project Status for the calculation):

  | | Private | Demo |
  |---|---|---|
  | Runs per hour / per day | 30 / 200 per user | 5 per 10 minutes, 10 per session; 100 per day demo-wide |
  | Concurrent runs | 1 per conversation, 2 per user | 1 per session |
  | Maximum user message | 16 KiB | 2 KiB |
  | Maximum assembled input | 64 KiB | 8 KiB |
  | Maximum output tokens | 2,048 (`gpt-6.2-sol`), 4,096 (`claude-sonnet-5-5`, thinking cannot be disabled) | 512 |
  | Allowed models | All four catalog models (D12) | `gpt-6-luna`, `claude-haiku-5-5` only |

- **Configurable limits:** all limits are configuration values, not constants.
- **True session-lifetime quota (accepted refinement):** the demo quota of 10 runs per session must not reset during a session.
  - **Why the existing counters cannot do it:** the Block 2.6 counters use fixed windows aligned to the Unix epoch, so a 2-hour window can roll over in the middle of a session.
  - **Anchored window:** Identity's quota mechanism gains a window anchored at the session's `created_at`, with one window that lasts at least the session lifetime. The scope key is the session ID and the window start is the session's creation time. The `demo_session` budget scope uses the same anchoring.
  - **When it is built:** in Block 3.6, with tests that cross an epoch-aligned boundary inside one session.
- **Run quotas versus attempt admission:** request quotas count logical runs and are consumed once, in transaction 1. Provider attempts do not consume run quota. Each attempt is admitted separately through its own budget reservation and claim, and a run has at most three attempts.

### D12–D13 — Model authorization and routing (accepted; details proposed)

**Implementation note (Block 3.7, completed and accepted 2026-12-17):**

- **Router:** the pure Model Router, its versioned policy table and the shared eligibility rules are implemented in `app/infrastructure/llm/router.py` and `eligibility.py`. The routing-policy assignment is a separate, versioned table, not part of each registry entry as D2–D5 first listed.
- **Admission:** routed admission, by replay of the decision, and decision persistence are implemented in the conversations module.

The decisions, guarantees and limitations are recorded in the [Block 3.7 implementation record](#block-37-implementation-record).

- **Manual selection:** executes the requested model if it is eligible, or returns a typed refusal: `model_not_allowed`, `capability_missing`, `context_exceeded`, `budget_insufficient`, `provider_not_approved_for_data`. It is never changed.
- **Automatic selection:** requires an explicitly authorized named policy. **Proposed Stage 3 policies:**
  - `rule.cost_first`: the cheapest eligible model;
  - `rule.balanced`: the preferred balanced model per principal kind, else the cheapest eligible;
  - `budget.aware`: `rule.balanced`, falling back to the cheapest eligible model whose worst-case reservation fits the remaining-budget snapshot, else refuse with `budget_insufficient`.
  - Private principals may use all three; demo principals `rule.cost_first` and `budget.aware` within the demo allowlist.
- **The reservation is authoritative:** the snapshot only ranks candidates. If the chosen candidate becomes unaffordable through concurrent consumption, the reservation fails and the request is **refused** with `budget_exceeded` and `retry_after`, for manual and automatic selection alike. There is no silent second decision. A transparent, recorded re-decision is a possible later extension.
- **Decision record:** requested model or policy, actual model, policy, decision reason and candidate count, stored on the run and on every attempt's usage record.
- **Out of Stage 3:** escalation (Stage 7) and LLM-based and evaluation-driven routing (Stage 8).

### D14 — SSE, cancellation and recovery (accepted; details proposed)

**Implementation note (Block 3.8, 2026-12-18):** Task 3.8.1 (approved) implemented the persistence of conversations, runs and messages, the combined chat principal, the chat error envelope and the conversation endpoints (C1–C4). Task 3.8.2 (approved) implemented run admission: the request contract and body limit, idempotency with the fingerprint, the owner limits, context assembly and atomic transaction 1 (C5–C7). Task 3.8.3 (accepted) implemented the run route, request-scoped SSE streaming and atomic finalization (C12–C14). Task 3.8.4 (accepted) implemented run status, cancellation, stale-run recovery and the usage projection (C8–C11). Task 3.8.5 recorded the closure verification (C15). See the [Block 3.8 implementation record](#block-38-implementation-record).

**Status of the details marked "proposed" in this decision (Block 3.10 reconciliation; no decision or semantic is changed):** every detail below was confirmed and implemented: the endpoints, idempotency, the run lifecycle, the event schemas and order, partial output, explicit cancellation with its supervisor polling, own-stream disconnect and the absence of proof of stopped billing in Block 3.8 (the server; records C1–C15 below), and the SSE client, its runtime validation, reconciliation through the run status and the Workspace in Block 3.9 ([Architecture §5.3](../ARCHITECTURE.md#53-state-management-approved)). The heading keeps its original wording so that links to it stay valid.

- **Endpoints (accepted; implemented in Block 3.8):**

  | Endpoint | Purpose |
  |---|---|
  | `POST /api/v1/conversations/{id}/runs` | Response `text/event-stream` |
  | `GET /api/v1/chat/runs/{run_id}` | Authoritative status, final message, usage and decision |
  | `POST /api/v1/chat/runs/{run_id}/cancel` | Idempotent `202` |

  Private and demo principals use the same paths with their own credentials. All lookups are owner-scoped and return `404` otherwise.
- **Idempotency (accepted refinement):**
  - **Client request ID:** the request body carries a client-generated `client_request_id` (UUID), unique per conversation.
  - **Request fingerprint:** the run stores a SHA-256 fingerprint of the canonical request: principal, conversation, user message content, selection mode and requested model or policy, and execution options.
  - **Reuse with the same fingerprint:** returns `409 run_exists` with the existing `run_id` and starts no provider call. The client then reads the run status.
  - **Reuse with a different fingerprint:** returns `422 idempotency_key_reused` and creates nothing.
  - **Retention:** the ID stays bound for the conversation's lifetime.
  - **One active run per conversation:** a partial unique index enforces it. A second concurrent submission returns `409 run_in_progress`.
- **Run lifecycle:** `admitted → streaming → completed | cancelled | failed`. Only the conditional transitions of D9 are allowed, and terminal states are final.
- **Event schemas and order:**
  1. `run.started` (run ID, actual model, decision);
  2. `message.delta`, zero or more (provisional text);
  3. `usage.updated`, optional (cumulative, marked provisional);
  4. exactly one of `run.completed` (final persisted message and usage), `run.cancelled` or `run.failed` (safe code), each after its commit.

  The envelope has `type`, `run_id`, a monotonically increasing `sequence`, a timestamp and `data`. The schemas are published as OpenAPI components and included in the generated contract. Retrieval, citation and tool events are not emitted in LLM-only chat.
- **Provisional versus persisted output:** deltas are provisional. Only the persisted message is the record.
- **Partial output (accepted; implemented in Block 3.8):** for a cancelled or failed run, partial text received so far is persisted as an assistant message with status `incomplete`. It is shown labelled as stopped or failed, and excluded from future context assembly.
- **Explicit cancellation:** the cancel endpoint records `cancel_requested_at`.
- **Polled detection (clarified at the Task 3.9.3 review; no change to the implementation):** the streaming request's supervisor reads the flag on a one-second timer, in its own task, even when the provider is silent. It does not read it on every provider event. One second is the polling period, not a guaranteed end-to-end latency (see below).
- **Cancel checks are short database operations (accepted refinement):** each check takes a pooled connection, runs one read of the cancel flag outside any explicit transaction, and returns the connection immediately. No connection or transaction is held while the provider executes. Checks run at most once per second per active run, so a cancel is normally seen within about one polling period of being recorded, plus query time, provider-stream shutdown and the committed finalization; no latency is guaranteed. On seeing it, the supervisor stops the work it controls and the run finalizes `cancelled` with the usage observed so far, settled as estimated unless final usage was received.
- **Asynchronous cancellation and the terminal race (clarified at the Task 3.9.3 review):** the cancel endpoint only records the request (`202` means recorded, not stopped). The run ends in whichever terminal state is committed first (D9): `cancelled`, but also `completed` or `failed` (a provider error, the output limit, the deadline) if the run reaches its own end before the flag is seen. The committed state is authoritative, and a client must not present a run that ended otherwise as cancelled.
- **Disconnect:** a client disconnect cancels the request task. Finalization runs in a shielded scope and persists `cancelled` (`client_disconnected`).
- **No proof of stopped billing:** closing the provider stream is never presented as proof that remote execution or billing stopped (neither provider documents it).
- **Clarification (architecture documentation audit, 2026-12-17; no change to the decision):** D14 is canonical for Stage 3 request-task execution. Five concepts are kept apart:

  | Concept | What it does and does not mean |
  |---|---|
  | Explicit cancellation | `POST …/cancel` records `cancel_requested_at` (idempotent `202`). The streaming request's supervisor polls the flag on a one-second timer (not on every provider event) and then finalizes `cancelled`; the interval is a polling period, not a guaranteed latency, and the run may reach another terminal state first, which is then authoritative |
  | Own-stream disconnect | The client closes the run's own event stream, which cancels the request task that executes the run. Shielded finalization persists `cancelled (client_disconnected)` where applicable. It never overwrites an already committed terminal state: the conditional transition of D9 decides races between cancellation, completion and failure. Aborting another request, such as a status read, cancels nothing |
  | Local task cancellation | Stops the work the application controls and closes the provider stream |
  | Provider-side cancellation | Not established by either; disconnect does not prove that the provider stopped processing or billing |
  | Financial settlement | Independent of the run outcome: an interrupted attempt is settled as possibly executed (I9), never released |

  Authoritative persisted state, the race semantics, `incomplete` partial output and the absence of event replay are unchanged. This is accepted design: persisted runs, the chat endpoints and SSE are implemented in Block 3.8. Block 3.6 implemented only the attempt-level settlement of interrupted attempts.
- **Deadlines (accepted refinement):**
  - **Fixed at admission:** each run stores `deadline_at = admitted_at + total run deadline` (D8: 120 s private, 60 s demo). Each attempt stores its own deadline, which is no later than the run's.
  - **Enforced by the executor:** the executing task enforces the deadline with an asyncio timeout. When it fires, the task closes the provider stream and finalizes the run as `failed` (`deadline_exceeded`).
  - **Heartbeat:** while a run executes, the task updates `heartbeat_at` with a short write every 10 seconds.
- **Protection against recovering a live execution:** stale recovery acts only on a run that meets all three conditions:
  1. it is still `admitted` or `streaming`;
  2. `now() > deadline_at + 5 minutes`;
  3. `heartbeat_at` is older than 60 seconds.

  A live executor finalizes by its deadline and keeps its heartbeat fresh, so it is never recovered. Only a hung or dead process meets all three conditions.
- **No conflicting outcomes or duplicate settlement:** recovery and finalization both use the conditional terminal transition (D9), and settlement uses the state-conditional reservation transitions (D7). Whichever arrives second changes no run state. If the late finalizer holds authoritative usage, it can only perform the single `settled_estimated → settled` reconciliation.
- **Stale-run recovery:**
  - **When a run is stale:** a run that meets the three conditions above.
  - **Where it is recovered:** recovery is lazy and bounded:
    - on `GET` of the run;
    - on a new submission in the same conversation;
    - in a bounded startup sweep in the API lifespan.

    No background platform is introduced.
  - **What recovery does:** it moves the run to `failed` (`interrupted`) and its open reservations to `settled_estimated`. Both are conditional, so recovery and a late finalization cannot both win. A late authoritative usage result reconciles once (D7).
- **No replay, no resubmission:** recovery never resubmits the paid request and never replays events.

### Model catalog enablement (accepted provisionally)

**Enablement result (Block 3.6 closure, 2026-12-16):**

- **Enabled:** `gpt-6-luna`, `gpt-6.2-sol` and `claude-haiku-5-5` passed the controlled inference verification and are enabled with `inference_verified_on: 2026-12-16`.
- **Disabled candidate:** `claude-sonnet-5-5`. Its production adaptive-thinking configuration was probed twice with synthetic multistep requests. R3 was inconclusive: it reported 0 thinking tokens, but block metadata was not yet recorded, so it could not show whether thinking occurred. R5 observed zero thinking tokens, zero thinking blocks, zero redacted blocks and zero signatures, so adaptive thinking did not occur on that request. Its runtime thinking requirements are therefore unresolved, and it stays disabled. It stays in the registry and is revisited only when Model Routing or Evaluations require it.
- **Private data:** `private_data_approved` stays false for every model.
- **Four separate properties:**
  - **execution enablement**: registry `execution_enabled`, set only with a recorded `inference_verified_on`;
  - **principal eligibility**: allowed principal kinds per model; the demo allowlist is `gpt-6-luna` and `claude-haiku-5-5`;
  - **private-data approval**: `private_data_approved`, false for all, so private principals are refused;
  - **API availability**: none until the chat endpoints exist (Block 3.8).

  An enabled model is therefore not yet usable through the product.
- **Verification evidence (final, accepted at closure):**
  - 17 provider requests: 16 in the main run and one Sonnet R5 probe, each one attempt, no retries;
  - 339,108 micro-USD reserved; 15,545 micro-USD calculated and settled (about 4.58 % of the reserved worst case);
  - all reservations settled with provider-reported usage; no outstanding reservation, overrun or budget rejection.

  Calculated cost is the application's estimate from provider-reported usage and registry prices, not a provider invoice.
- **Sonnet 5.5 evidence:** the R3 result (0 thinking tokens) is inconclusive, because block metadata was not yet recorded. R5 observed zero thinking tokens, zero thinking blocks, zero redacted blocks and zero signatures, so adaptive thinking did not occur on that request.
  - This is not classified as a provider or adapter defect.
  - Three requirements stay unverified: thinking counted within `max_tokens`, long thinking within the first-delta and idle timeouts, and thinking blocks passing through the adapter at runtime.
  - The accepted decision is to keep Sonnet 5.5 disabled (I13).

Details: [Project Status](../PROJECT_STATUS.md#block-36--application-admission-budget-reservation--reconciliation).

- **Provisional catalog:** the four-model catalog (Project Status, Block 3.1) is accepted provisionally.
- **Disabled until verified:** each entry is created with `execution_enabled: false`, and a capability without recorded evidence counts as absent. An entry is enabled only after the following are verified and recorded with dates:
  - the exact model ID;
  - its capabilities (streaming, structured output, reasoning or thinking control);
  - its availability in the developer's account;
  - prices, context and output limits;
  - its provider-specific usage semantics.
- **Private data:** `private_data_approved` stays false until that provider's account-level data-handling settings are confirmed.

### D15–D18 — Telemetry, real calls, ownership and prompts (accepted)

- **Telemetry:**
  - **Usage records:** no prompt or response content, and safe reason codes only. Each record holds:
    - the provider request ID;
    - requested and actual model, policy and reason;
    - estimated, reported and settled values with their basis;
    - latency and attempt number;
    - prompt and pricing versions.
  - **Audit:** `budget.exceeded` is bounded, once per scope window.
- **Real provider calls:** no real paid call before Block 3.6. Until then: scripted fakes, and the real SDKs against mock HTTP transports.
- **Conversation ownership:**
  - **Private:** owned by `PrivatePrincipal.user_id`.
  - **Demo:** owned by the demo session.
  - **Queries:** owner-scoped, returning `404`.
  - **Tests:** two-user and demo-versus-private negative tests from Block 3.8.
- **Prompts and structured output:**
  - Prompt templates are repository-versioned, and the version is recorded on runs and usage.
  - Structured output is a gateway capability validated with Pydantic.
  - Model-driven tools are never executed in chat: a tool request (`tool_use` or a function call) fails the run with `unexpected_tool_request`.

### D19 — Provider features (accepted)

- **Off:**
  - hosted or server tools;
  - silent fallback, including Anthropic `fallbacks`;
  - application-controlled prompt caching: no `cache_control`, and no OpenAI cache breakpoints;
  - OpenAI background mode;
  - batch, fast, priority and regional tiers.
- **Automatic caching:** Anthropic caches only on request. OpenAI's automatic caching is avoided for GPT-5.6-and-later models by sending `prompt_cache_options: {"mode": "explicit"}` with no breakpoints. **Corrected in Block 3.3:** the default mode is `implicit`, which creates one automatic breakpoint with cache writes, so placing no breakpoints alone does not avoid caching; in explicit mode with no breakpoints "the request does not use prompt caching or create cache writes" (prompt-caching guide and SDK 3.66.0 types, read 2026-12-15). Approved at Block 3.3 closure (2026-12-15); the runtime behaviour is verified in Block 3.6, and if caching occurs anyway the worst case must use the most expensive input-category rate. Cache usage fields are always accounted (D2–D5), and cache usage reported anyway is flagged.
- **OpenAI storage:** `store: false` on every Responses request.
- **Retention:** disabled storage is not zero data retention. Both providers still keep API data for up to 30 days for abuse monitoring unless a ZDR arrangement exists. No ZDR is assumed.

### D20 — Dependencies (accepted in principle; findings 2026-12-15)

| Package | Latest (registry, 2026-12-15) | License | Python / peers | Direct dependencies and notes | Proposed |
|---|---|---|---|---|---|
| `openai` | 3.69.1 (published 2026-12-14) | Apache-2.0 | ≥3.10; classifiers include 3.13 | `httpx2`, `anyio`, `jiter`, `pydantic`, `sniffio`, `typing-extensions` | **Installed in 3.3:** `>=3.66.0,<3.67` → 3.66.0 (published 2026-12-07); accepted at Block 3.3 closure |
| `anthropic` | 2.21.0 (published 2026-12-14) | Apache-2.0 | ≥3.10; 3.13 | `httpx2`, `anyio`, `jiter`, `pydantic`, `docstring-parser`, `opentelemetry-api`, `sniffio`, `typing-extensions` | **Installed in 3.4:** `>=2.18.0,<2.19` → 2.18.0 (published 2026-12-07); accepted at Block 3.4 closure |
| `httpx2` (transitive) | 2.18.1 | BSD-3-Clause | ≥3.11 | `httpcore2`, `anyio`, `idna`, `truststore` (operating-system trust store instead of `certifi`) | Reviewed with the SDKs |
| `tiktoken` | 0.14.0 (2026-08-17) | MIT | ≥3.9; cp313 wheels | `regex`, `requests`; downloads encoding files on first use unless cached; no `gpt-6*` mapping | Not installed in Stage 3 (D5) |
| `tenacity` | 9.2.1 | Apache-2.0 | ≥3.10 | none | Not installed in Stage 3 (D8) |
| `@tanstack/react-query` | 5.108.7 | MIT | React ^18 or ^19 | `@tanstack/query-core` | Install in 3.9 |
| `react-markdown` | 10.1.0 (2025-03-07) | MIT | React ≥18 | unified/remark/rehype packages | Install in 3.9 |

- **HTTP stack:** the earlier note "Anthropic SDK 1.x on httpx2" is corrected. The current Anthropic SDK is 2.x, and **both** official SDKs now depend on `httpx2` 2.x (maintained under the `pydantic` GitHub organization), a separate package from the project's `httpx` 0.29 (used by the Auth0 key-set client). The API process will therefore carry two HTTP client stacks.
- **SDK transports:** both SDKs take their own HTTP client, so mock transports in tests must be built for `httpx2`. The exact SDK client and transport interfaces are verified from the SDK source at installation, not assumed.
- **Supply chain (accepted refinement):**
  - **Version choice:** at installation, prefer a stable, compatible SDK release over automatically installing the newest one. The latest releases (one day old on 2026-12-15) are not chosen by default.
  - **Release age:** a release about seven days old is a preference, not a security or stability guarantee.
  - **Before installing:** review compatibility (Python 3.13, `pydantic`, `anyio`), known defects (changelog and issues), the transitive dependency tree, licenses and `pip-audit` findings.
  - **Pinning:** pin with an upper bound, following the project's version-constraint policy.

### Block 3.6 implementation record (accepted 2026-12-16)

Each material decision of Block 3.6 below records the problem, the decision, the rationale, its guarantees and limitations, and the evidence. "Tests" refers to `apps/api/tests/integration/test_llm_execution.py` (PostgreSQL, runtime role `aiel_app`) unless stated otherwise. Implementation details and the full verification table are in [Project Status](../PROJECT_STATUS.md#block-36--application-admission-budget-reservation--reconciliation).

**I1 — Quota versus monetary budget**

- **Problem:** a request quota (how many runs) and a monetary budget (how much an attempt may cost) need different units, windows and lifecycles. Merging them would either charge retries as new runs or let a run's retries escape the budget.
- **Decision:** both are owned by Identity, but as separate mechanisms.
  - **Quota:** counts logical runs in `quota_counters`, one unit per run, consumed in transaction 1.
  - **Budget:** holds micro-USD per provider attempt in `budget_windows` and `budget_reservations`.
  - **Separation:** neither consumes the other.
  - **Demo session limits:** the per-session demo quota and the `demo_session` budget use one window anchored at the session's creation (D11).
- **Rationale:** retries are new attempts that need money but are not new user requests (D8, D11).
- **Guarantees:** one quota unit per run, regardless of attempts; every attempt holds its own reservation; demo session limits never reset during a session.
- **Limitations:** epoch-aligned quota windows still admit up to twice a limit across a window boundary (Block 2.6). The anchored window relies on the fixed two-hour session lifetime.
- **Evidence:** tests `test_run_quota_is_consumed_once_per_run_…`, `test_connect_failures_are_retried_…` (one quota unit over three attempts) and `test_demo_budget_and_run_limits_are_per_session_and_anchored`; unit tests in `test_llm_execution_policy.py`.

**I2 — Atomic multi-scope reservation and concurrency**

- **Problem:** concurrent admissions must never reserve more than the configured available budget in any scope, and a partial reservation must never remain.
- **Decision:** in one transaction, one conditional upsert per scope window. A new window is inserted only if `amount ≤ limit`; an existing one is updated only `WHERE reserved + settled + amount ≤ limit`. The first refusal raises `BudgetExceededError`, and the caller rolls back the whole transaction (quota, attempt row, every scope).
- **Rationale:** PostgreSQL serializes concurrent upserts of one row and re-checks the condition against the committed value at `READ COMMITTED`. This needs no table locks and no `SERIALIZABLE`.
- **Guarantees:** the sum of open reservations and settled charges admitted by reservations never exceeds a scope's limit. A rejection leaves nothing behind except a rejection count and at most one `budget.exceeded` audit record per scope window.
- **Limitations:** settled charges can exceed the limit through overruns (I7). The lock-free remaining-budget snapshot is only for ranking (Block 3.7).
- **Evidence:** `test_concurrent_admission_never_exceeds_the_budget` (20 concurrent: exactly 4 fit, 16 rejected, one audit record, no residue) and `test_rejected_admission_rolls_back_…`. Mutation check: removing the limit condition is caught.

**I3 — Fixed lock acquisition order**

- **Problem:** two transactions that touch the same scope rows in different orders can deadlock.
- **Decision:** every reservation, settlement adjustment and recovery touches scope rows in the order `project_global → demo_global → private_user → demo_session`, then by key. Quota counters keep their own fixed order (Block 2.6). Within one admission, quota rows are touched before budget rows.
- **Rationale:** a single global order removes lock cycles between ledger operations without coarser locks.
- **Guarantees:** no deadlock between ledger operations that follow the order.
- **Limitations:** it does not rule out every possible deadlock with unrelated statements. PostgreSQL would abort one transaction, and the request then fails closed. The order is enforced by code and review, not by the database.
- **Evidence:** the concurrent admission test ran without deadlocks; code review (`_ORDER` in `budgets.py`).

**I4 — Transaction boundaries and external provider execution**

- **Problem:** holding a database transaction or connection across a provider call ties pool capacity and row locks to provider latency, and a crash leaves locks behind.
- **Decision:** short transactions only:
  1. transaction 1: admission (quota, attempt, reservation);
  2. the claim transaction;
  3. the provider stream, outside any transaction;
  4. transaction 2: finalization (finish, usage record, settlement), retried once on a database error.
- **Rationale:** D9–D10. The provider call is the slowest and least reliable step.
- **Guarantees:** no transaction or row lock is held while the provider executes. Each state change commits on its own, so a crash leaves a recoverable state (I10).
- **Limitations:** a crash between the provider call and finalization leaves an `executing` attempt until recovery (I10). A failed second finalization leaves the attempt to recovery as well.
- **Evidence:** the executor structure in `execution.py`; the cancellation and recovery tests.

**I5 — Atomic execution claim and single use**

- **Problem:** an immutable grant can be replayed, and two workers or a retry loop could execute the same paid attempt twice.
- **Decision:** before every provider request, a short transaction runs `UPDATE chat_attempts SET state = 'executing' … WHERE id = :id AND state = 'authorized' AND deadline_at > now()`. The grant is built only if exactly one row changed, and it carries the same absolute deadline the gateway enforces. The gateway's in-process guard is a second line.
- **Rationale:** the database claim holds across processes and restarts; the in-process guard does not.
- **Guarantees:** an attempt is sent to a provider at most once, and never after its deadline. A retry is always a new attempt.
- **Limitations:** the deadline is set on the application clock and compared with the database clock, so clock skew changes the effective deadline.
- **Evidence:** `test_concurrent_claims_execute_an_attempt_once`, `test_grant_deadline_is_the_attempt_deadline` and `test_expired_and_abandoned_…` (claim refused after the deadline). Mutation checks: dropping the state or the deadline condition is caught.

**I6 — Idempotent settlement and late reconciliation**

- **Problem:** finalization, recovery and a late finalizer can race, and a repeated finalization after an ambiguous commit must not charge again.
- **Decision:** all reservation transitions are state-conditional: `reserved → settled | settled_estimated | released`, and once `settled_estimated → settled`. Only the writer whose update changed the row adjusts the original windows, in the same transaction. Late reconciliation adjusts by `calculated − previously settled` and keeps the previous amount.
- **Rationale:** D7. Conditional updates make every transition exactly-once without distributed coordination.
- **Guarantees:** an attempt is charged once. A repeated or concurrent settlement, release or recovery changes nothing (`NO_CHANGE`). Usage records may hold several historical sources, but the ledger never double-counts (I11).
- **Limitations:** no external usage source exists for later reconciliation in Stage 3.
- **Evidence:** `test_settlement_transitions_are_idempotent`, `test_late_authoritative_usage_reconciles_…` and `test_finalization_recovery_and_reconciliation_charge_once` (double finalization, double recovery, two concurrent late finalizers). Mutation check: an unconditional settlement is caught.

**I7 — Conditional reservation bounds and overrun accounting**

- **Problem:** the worst-case reservation is computed from an input estimate, the output cap and the standard prices. Real usage can exceed it, through caching, input above the estimate or non-standard terms.
- **Decision:** the reservation is a conditional bound, not a guarantee. A charge above it is settled in full; the excess over the attempt's reservation is added to `overrun_micro_usd`. Settled amounts count against later admission.
- **Rationale:** D7 forbids absorbing or dropping real cost. Counting the overrun blocks further unaffordable admission until the window ends.
- **Guarantees:** recorded spend is never lowered to fit a reservation, and an overrun blocks further admission in its windows.
- **Limitations:** one attempt can exceed its reservation, and therefore a window limit. Application-side limits cannot guarantee the provider's invoice; the provider-side spend limits are the outer layer.
- **Evidence:** `test_overrun_is_charged_in_full_and_blocks_further_admission`. Mutation check: dropping the overrun is caught. Live verification: no overrun. Final totals over 17 provider requests: 15,545 micro-USD calculated and settled of 339,108 reserved (about 4.58 %); the 4.1 % reported after the first 16-request run is historical (Project Status).

**I8 — Retry safety**

- **Problem:** retrying an attempt that may have reached the provider can bill twice.
- **Decision:** retry only after `provider_connection_failed`, which requires transport evidence that no request bytes were sent, a `not_executed` cost basis and no delivered delta. Each retry is a new attempt with its own admission checks, reservation and claim, within the same run deadline, with no new quota unit and no model change. Retries are immediate (no backoff) and bounded by `max_attempts` (3 in the application; 1 in the controlled verification).
- **Implemented predicate** (`ChatExecutor`, `app/modules/conversations/execution.py`): a further attempt is admitted only when all of these hold:
  - the finalized attempt's cost basis is `not_executed`;
  - its error code is `provider_connection_failed`;
  - no delta was delivered;
  - the attempt number is below `max_attempts`.

  The adapters assign `provider_connection_failed` only to a connection-establishment failure (`httpx2.ConnectError` or `httpx2.ConnectTimeout` beneath the SDK's connection error). A connect timeout before any byte was sent is therefore retryable; read timeouts, rate limits, 5xx responses and failures after sending are not. The new attempt keeps the run's deadline and can only be claimed while `deadline_at > now()`. It is admitted, reserved, claimed and accounted separately, without a new quota unit.
- **Rationale:** D8 allows retries only on established non-execution. General retry guidance (Engineering Standards §3.5) is broader; this LLM-specific policy is stricter.
- **Guarantees:** no retry of a possibly executed attempt; at most `max_attempts` provider requests per run.
- **Limitations:** immediate retries do not help with longer outages. Spend-limit and other rejections are never retried.
- **Evidence:** `test_connect_failures_are_retried_…` (real OpenAI SDK), `test_retries_stop_after_three_attempts`, `test_only_connection_failures_are_retried`, `test_possibly_executed_failures_are_not_retried_…` and `test_max_attempts_one_disables_retries`. Mutation checks: retrying any not-executed failure, and consuming quota on retries, are caught.

**I9 — Cancellation and uncertain provider execution**

- **Problem:** a cancelled request task or a closed client stream does not prove that the provider stopped executing or billing.
- **Decision:** on `CancelledError` or `GeneratorExit`, the attempt is finalized in a shielded step as `possibly_executed`, with any observed usage kept as `partial`, and settled as estimated (at least the reservation). The interruption is then re-raised. Partial, missing, contradictory (`not_sent` with usage) and pricing-uncertain usage is settled the same way. Only `not_sent` without usage is released.
- **Rationale:** neither provider documents that closing a stream stops billing (D14), so uncertainty is settled conservatively.
- **Guarantees:** unknown consumption is never recorded as zero, and a cancelled attempt is never released.
- **Limitations:** estimated charges can overstate real spend. A second cancellation during the shielded finalization leaves it running in the background.
- **Evidence:** `test_cancellation_settles_as_possibly_executed_…`, `test_closing_the_event_stream_finalizes_…` and `test_incomplete_or_uncertain_usage_settles_conservatively` (partial, missing, contradictory, uncertain). Mutation check: unfinalized cancellation is caught.

**I10 — Stale attempt recovery**

- **Problem:** a crashed or hung executor leaves attempts `authorized` or `executing`, with funds held indefinitely.
- **Decision:** `recover_stale` is bounded and uses `FOR UPDATE SKIP LOCKED`.
  - **Never claimed:** an `authorized` attempt past its deadline can no longer be claimed, so no request was or will be sent. It becomes `expired` and is released.
  - **Abandoned:** an `executing` attempt past its deadline plus 5 minutes becomes `recovered` and is settled as estimated at the full reservation, with a `recovery` usage record.
- **Rationale:** the executor enforces the deadline, so a live one never meets the condition. Releasing only unclaimed attempts follows D8.
- **Guarantees:** recovery and a late finalization cannot both win, and recovery repeated changes nothing.
- **Limitations:**
  - the heartbeat condition of D14 and the triggers (on run read, new submission and startup) belong to runs (Block 3.8);
  - clock skew affects the grace period.
- **Evidence:** `test_expired_and_abandoned_attempts_are_recovered_once` and `test_finalization_recovery_and_reconciliation_charge_once`. Mutation check: recovery releasing claimed attempts is caught.

**I11 — Financial ledger versus historical usage records**

- **Problem:** cost history, audit and the authoritative balance have different integrity needs. Mixing them would let a history insert change money, or a balance change rewrite history.
- **Decision:**
  - **Ledger:** the Identity ledger (`budget_windows`, `budget_reservations`, `budget_reservation_scopes`) is the only financial state, changed only by the conditional transitions above.
  - **History:** Telemetry's `llm_usage_records` is insert-only history, at most one record per attempt and source (`finalization`, `reconciliation`, `recovery`). It holds attribution, tokens, flags, estimates, the reserved, calculated, observed and charged amounts with their bases, and safe codes, never content.
  - **Runtime privileges:** the runtime role cannot read, update or delete usage records, cannot delete ledger rows and cannot change reservation scopes.
- **Rationale:** D1 and D15 ownership; least privilege (ADR-0007).
- **Guarantees:** balances come from the ledger alone; several records for one attempt never imply several charges.
- **Limitations:** insert-only for the runtime role is not immutability against the table owner. There is no retention policy yet (Stage 10).
- **Evidence:** `test_tables_owner_and_runtime_privileges`, `test_runtime_role_cannot_rewrite_the_ledger_or_read_usage` and the charge-once test.

**I12 — Controlled live inference verification harness**

- **Problem:** enabling a model requires observed runtime behaviour: event order, usage, structured output, reasoning and caching. That needs real paid calls before the Router (3.7) and the chat runs (3.8) exist, without opening any production path or private-data approval.
- **Decision:**
  - **Location:** `apps/api/tools/inference_verification.py`, outside the `app` package and not importable by the application. It is a dry run unless explicitly executed with an approved limit.
  - **Execution path:** it executes through the normal `ChatExecutor`, gateway and ledger against the development database.
  - **Synthetic isolation:** every request runs as a synthetic demo principal (data class `demo`), in an in-memory registry copy that enables only the selected models for that run. No catalog entry, production policy or setting changes, and the gateway still enforces the data-class rule.
  - **Bounds:**
    - a request cap with retries disabled (`max_attempts=1`);
    - an additional verification allowance: before every admission, the harness stops unless this run's charges so far (overruns included) plus the next worst-case reservation fit the approved amount;
    - stop conditions defined before execution.
- **Rationale:** real behaviour can only be observed live, and running through the real execution path verifies it as well. Isolation keeps a verification run from changing what the product may execute.
- **Guarantees:** the harness cannot enable a model or approve private data for the application, and it cannot send private data. Its admissions pass the same ledger checks as any attempt.
- **Limitations:**
  - It is a verification tool, not a production budget layer (I14).
  - Its allowance counts only the current run's charges, while the shared ledger windows also hold earlier spending that day, so the ledger limits were set to the prior amount plus the allowance.
  - A single attempt can still be charged above its reservation, and the provider invoice is outside its control.
  - A passing probe shows behaviour on the tested requests only.
- **Evidence:** the final totals in [Model catalog enablement](#model-catalog-enablement-accepted-provisionally); harness and admission tests (one connect failure gives exactly one provider request with `max_attempts=1`); the procedure and evidence summary in [Project Status](../PROJECT_STATUS.md#block-36--application-admission-budget-reservation--reconciliation).

**I13 — Reasoning observability without content**

- **Problem:** a missing or zero thinking-token count cannot distinguish "no thinking" from "thinking not reported". On Claude Sonnet 5.5, thinking text is omitted by default while the blocks still stream, and the adapter had reduced thinking blocks to activity events. The first Sonnet result (R3) was therefore inconclusive.
- **Decision:**
  - `AttemptOutcome.reasoning` (`ReasoningObservation` in `contracts.py`) records the number of thinking blocks, redacted thinking blocks and signatures, and whether a thinking-token count was reported at all.
  - It never holds thinking text or signature values.
  - A missing count is not turned into zero.
  - Sonnet 5.5, whose thinking cannot be disabled, stays a disabled candidate while its thinking requirements are unobserved (developer decision at Block 3.6 closure).
- **Rationale:** enablement decisions need evidence that separates absence from non-reporting, and reasoning content must stay out of storage (D15).
- **Guarantees:** reasoning evidence is metadata only, and an unreported count is recorded as unreported.
- **Limitations:**
  - Adaptive thinking decides per request whether to think, so a probe cannot force a thinking block at the production setting.
  - The three Sonnet 5.5 runtime requirements stay unverified (see the enablement result).
- **Evidence:** adapter tests (display `omitted` and `summarized`, missing count, redacted block, no thinking); the R5 probe (zero count, blocks and signatures); Sonnet 5.5 disabled by developer decision at closure.

**I14 — Layered spending protection**

- **Problem:** application estimates cannot bound the provider's invoice, and verification runs spend real money.
- **Decision:** three layers with different owners and semantics:

  | Layer | Owner | What it enforces |
  |---|---|---|
  | Application ledger (D6–D7, I2, I7) | Identity, for every attempt | The only product-enforced spending limit, per scope window, on open reservations plus settled charges. Overruns block further admission |
  | Verification allowance (I12) | The harness only, per run | The run's charges plus the next worst case fit the approved amount; checked in addition to the ledger. Not part of the product |
  | Provider spend controls | Developer account configuration | Project, key, organization and workspace limits with the provider's own enforcement, granularity and propagation delay |
- **Rationale:** each layer covers a failure the others cannot. The ledger covers concurrency and per-scope limits; the allowance covers bounded experiments; the provider controls cover application defects and leaked keys.
- **Guarantees:** concurrent admission never exceeds the ledger's configured limits. Provider controls cap provider-side spend within their own semantics.
- **Limitations:**
  - None of the layers is an exact invoice guarantee.
  - Provider spend-limit rejections are classified `provider_spend_blocked` and settled conservatively (D8); detection of some provider spend-limit messages is a documented heuristic.
  - Account identifiers and limit amounts are configuration, recorded only in Project Status.
- **Evidence:** the ledger tests of I2 and I7; the provider account configuration recorded in [Project Status](../PROJECT_STATUS.md#block-31--provider-verification--llm-execution-design).

### Block 3.7 implementation record

Status: R1–R5 (Task 3.7.1), R6–R8 (Task 3.7.2) and R9 with the R7 correction (Task 3.7.3) implemented and verified; Block 3.7 completed and accepted 2026-12-17.

Code:

- **Task 3.7.1:**
  - `app/infrastructure/llm/router.py`: `ModelRouter`, `RoutingRequest`, `RoutingDecision`, `RoutingPolicyTable`, `ROUTING_POLICY_TABLE`;
  - `app/infrastructure/llm/eligibility.py`: `check_eligibility`, `model_refusal`, `model_output_limit`, `exceeds_context`.
- **Task 3.7.2:**
  - `app/modules/conversations/execution.py`: `ChatExecutor.route`, the decision-based `ChatExecutor.admit`, `_verify_decision`;
  - routing columns: `chat_attempts` and `llm_usage_records` (`RoutingRecord` in telemetry);
  - migration `7a1c4e9b2d60`.

Tests:

- unit: `tests/unit/test_llm_router.py`, `tests/unit/test_llm_eligibility.py`;
- PostgreSQL integration: the routed-admission tests in `tests/integration/test_llm_execution.py` and the routing-migration tests in `tests/integration/test_migrations.py`.

**R1 — Router responsibility and boundary**

- **Problem:** model choice must be explainable and testable without providers. It must never authorize spending or bypass the policies admission and the gateway enforce.
- **Decision:**
  - `ModelRouter.route(RoutingRequest)` returns a `RoutingDecision` or raises `RoutingRefusalError` with a safe code.
  - It is pure: no I/O, no database, no provider call and no clock (the caller passes `now`). It lives in the shared LLM infrastructure, under the existing `llm-infrastructure-independent` and `provider-sdks-in-adapters` Import Linter contracts.
  - The principal kind and data class arrive as exact enum members mapped by the application. Untrusted values raise `TypeError`, and a data class that does not match the kind is rejected.
- **Rationale:** ADR-0006 separates selection from execution. Registry describes, Router decides, Application authorizes, reserves and issues the grant, Gateway revalidates and executes.
- **Alternatives:**
  - A router inside Conversations: rejected, it would mix selection policy into the use case and contradict ADR-0006's location.
  - An LLM classifier: an extra call with cost and nondeterminism; a Stage 8 experiment.
- **Guarantees:** a decision is a recorded choice and nothing else.
- **Limitations:**
  - A `RoutingDecision` is not an authorization token. Frozen dataclasses do not establish authenticity.
  - Admission must re-check every constraint and recompute the reservation it holds (Task 3.7.2). The decision's `estimated_worst_case_micro_usd` is advisory.
- **Evidence:** untrusted-input tests; `test_routing_never_changes_the_catalog_state`; Import Linter (10 contracts kept, now covering both new modules).

**R2 — Versioned routing policy table**

- **Problem:** which policies a principal kind may use, and which model `rule.balanced` prefers, must be reviewed and reproducible.
- **Decision:** `ROUTING_POLICY_TABLE`, version `2026-12-17.1`:
  - **Private:** `rule.cost_first`, `rule.balanced`, `budget.aware`; preferred `openai:gpt-6.2-sol`.
  - **Demo:** `rule.cost_first`, `budget.aware`; preferred `anthropic:claude-haiku-5-5`, used by `budget.aware`.
  - The router enforces the table and refuses any other policy with `policy_not_allowed`. Construction fails fast if a kind lacks its allowed policies or a needed preference, or if a preference names a model outside the registry.
- **Rationale:** a decision affecting security and cost belongs in reviewed code, versioned with the registry, not in runtime settings.
- **Guarantees:**
  - a demo principal cannot select `rule.balanced`;
  - a preference never overrides eligibility;
  - the version is recorded on every decision.
- **Limitations:**
  - The preferences are provisional heuristics, not evidence of better quality; comparative evaluations follow in Stage 8.
  - Authorization is per principal kind only; there is no per-user policy authorization.
- **Evidence:** `test_demo_principals_may_not_use_rule_balanced`, `test_shipped_policy_table_matches_the_approved_policy`, `test_router_rejects_a_policy_table_that_does_not_match_the_registry`. Mutation check: accepting any policy for any kind is caught.

**R3 — Shared eligibility rules**

- **Problem:** if the router filtered candidates with its own copy of the rules, it could select a model the gateway refuses, or miss one it accepts. Duplicated policy checks were the kind of drift the documentation audit found.
- **Decision:**
  - One pure module, `eligibility`, holds the model-level rules in a fixed order:
    1. enablement;
    2. principal kind;
    3. private-data approval;
    4. capabilities ("unverified" counts as absent);
    5. output limit;
    6. input and 90 % context;
    7. an effective price set.
  - `check_eligibility` applies all of them for the router and returns the request-specific worst-case estimate.
  - `revalidate_grant` calls the same rule functions. Its grant-specific checks stay where they were: types, mismatch, deadline, single use and reservation amount.
  - A model without an effective price set is `model_not_enabled`, the code admission already uses.
- **Rationale:** one definition removes drift between routing, admission and execution.
- **Alternatives:** a router-owned copy (drift risk); routing by calling admission (couples the pure router to the database use case).
- **Guarantees:**
  - the router and the gateway agree on every model-level outcome of the tested matrix;
  - the gateway's existing refusal order and codes are unchanged.
- **Limitations:** parity is shown for the tested matrix, not proven for every input. Admission's input-size check (`input_too_large`) stays an application rule.
- **Evidence:**
  - `test_eligibility_and_gateway_revalidation_agree`: 144 cases (each catalog model in six variants × two principal kinds × three requests), covering every eligibility outcome;
  - the existing gateway, registry and adapter tests unchanged (324 passed after the refactor);
  - mutation checks: dropping the private-data, enablement or context rule is caught.

**R4 — Deterministic selection, tie-breaking and reasons**

- **Problem:** automatic routing must give the same answer for the same input and explain it. Two catalog models (`gpt-6-luna`, `claude-haiku-5-5`) currently have identical prices and, for typical requests, identical worst-case estimates.
- **Decision:**
  - **Manual:** the requested model or the specific refusal (`model_not_allowed`, `model_not_enabled`, `provider_not_approved_for_data`, `capability_missing`, `context_exceeded`); never another model.
  - **Automatic:** every registry entry is checked. Eligible candidates are ranked by the request-specific worst-case estimate, the same bound the reservation and the gateway use, cheapest first. Ties are broken by explicit catalog order.
    - `rule.cost_first` → `cheapest_eligible`.
    - `rule.balanced` → `preferred_eligible`, or `preferred_ineligible_cheapest`.
    - No eligible candidate → `no_eligible_model`, with per-code exclusion counts.
  - **Recorded on every decision:** mode, requested model or policy, reason, candidate and eligible counts, the registry version and the policy version.
- **Rationale:** a request-specific estimate reflects tiers and output caps where a list price would not. Catalog order is explicit and reviewed.
- **Alternatives:** static list prices (wrong for long inputs and large outputs); tie-breaking by model key or provider (arbitrary, not reviewed as ordering).
- **Guarantees:** the same request, registry version and policy version give the same decision. No automatic choice is ever a technical fallback, because nothing is switched after a decision.
- **Limitations:** the cheapest worst case is not the cheapest actual cost. Reasons are policy-level codes, not explanations of model quality.
- **Evidence:** `test_cost_first_ranks_by_the_request_specific_worst_case` (the order flips between a short and a long request); `test_catalog_order_is_the_tie_breaker`; `test_demo_cost_first_breaks_the_luna_haiku_tie_by_catalog_order`; `test_manual_selection_is_never_substituted`. Mutation checks: a reversed tie-breaker, ranking by list order and manual substitution are each caught.

**R5 — Budget-aware selection with an advisory snapshot**

- **Problem:** `budget.aware` must avoid choosing a model that clearly cannot be afforded. Only the atomic reservation can decide affordability under concurrency.
- **Decision:**
  - `budget.aware` takes the `rule.balanced` choice if its worst case fits the caller's snapshot (`budget_fit_preferred`). Otherwise it takes the cheapest eligible model that fits (`budget_fit_cheapest`). Otherwise it refuses with `budget_insufficient`.
  - Only `budget.aware` accepts a snapshot; passing one with any other selection raises `ValueError`, so no other selection appears budget-checked. Manual selection has no snapshot.
  - A negative snapshot (after an overrun) fits nothing.
- **Rationale:** D13 says the snapshot only ranks.
- **Guarantees:** `budget.aware` never selects a model whose worst case exceeds the snapshot.
- **Limitations:**
  - The snapshot can be stale; the reservation stays authoritative.
  - A failed reservation is refused with `budget_exceeded` and is never re-routed. That refusal and the snapshot read are implemented in Task 3.7.2.
- **Evidence:** `test_budget_aware_takes_the_preference_if_it_fits_else_the_cheapest_fit` (boundaries at exactly the preferred worst case and one micro-USD below); `test_budget_aware_refuses_when_nothing_fits_the_snapshot` (zero and negative). Mutation check: ignoring the snapshot is caught.

**R6 — Routed admission: a decision is replayed, never trusted**

- **Problem:** `admit()` receives a `RoutingDecision` from its caller. A decision can be fabricated, stale (an older registry or policy version) or altered: another model, a cheaper estimate, another reason. Frozen dataclasses do not establish authenticity, so admission cannot rely on the decision's fields.
- **Decision:** `ChatExecutor.route(principal, selection, request)` is the normal path. It checks the input cap, reads the snapshot for `budget.aware` only, calls the router and writes nothing. `ChatExecutor.admit(principal, decision, request, run_id=…)` then, before anything is written:
  1. checks exact field types; a plain string never passes for an enum (`routing_decision_invalid`);
  2. checks that the decision's registry and policy versions are the executor's (`routing_decision_stale`);
  3. rebuilds the routing request from the server-side principal, the request and the decision's own inputs: manual or automatic selection, and the snapshot for `budget.aware`. An inconsistent shape, such as a manual decision with a policy, is `routing_decision_invalid`;
  4. replays the pure router. A refusal returns its code (for example `policy_not_allowed` or `model_not_allowed`). Any difference from the replayed decision is `routing_decision_mismatch`: model, reason, counts, advisory estimate or versions;
  5. runs the existing admission plan, which recomputes the estimate and the worst-case reservation from the registry. The gateway's revalidation runs again before the provider call.

  No admission path takes a bare model key. Retries reuse the run's verified decision (R8).
- **Rationale:** the router is pure and deterministic, so a replay is a complete consistency check. It re-applies the policy table and every eligibility rule without a second rule set.
- **Alternatives:**
  - Signing decisions (an HMAC): adds key management to an in-process value, without stopping a caller that holds the key.
  - Routing inside `admit()`: rejected by the approved design, which keeps routing separately observable and refusable before admission.
  - Field-by-field checks without replay: would duplicate routing semantics.
- **Guarantees:**
  - an admitted attempt's model, policy, reason and counts are exactly what the router decides for that principal kind, request, registry version and policy version;
  - the reservation never uses the decision's estimate;
  - every refusal writes nothing and consumes no quota.
- **Limitations:**
  - Replay is a consistency check, not proof of authenticity: it shows that the decision is what the router decides for these inputs, not that the inputs came from a trusted source.
  - The `budget.aware` snapshot inside a decision is caller-reported and not re-read. A forged, higher snapshot can only steer the choice among models that are eligible and allowed for the policy. It never authorizes spending, because the reservation decides.
  - Callers must therefore be trusted application code; R9 sets the API boundary.
  - Replay uses the clock at admission: a decision made before a price change or a UTC day boundary is refused as a mismatch (fail closed).
- **Evidence:**
  - `test_forged_stale_and_mismatched_decisions_are_refused_before_any_write`: 15 forged variants plus a non-decision object, each refused with no attempt, quota unit, reservation or budget window written;
  - `test_a_decision_is_bound_to_its_principal_kind_and_request`;
  - mutation checks: dropping the replay comparison, dropping the version check, and accepting the caller's decision without replay are each caught.

**R7 — Decision persistence and historical records**

- **Problem:** routing must be auditable per attempt, and the Block 3.6 rows have no routing decision. That metadata must not be invented, and a new row must never omit it.
- **Decision:**
  - **Columns:** `chat_attempts` and `llm_usage_records` gain `routing_status`, `routing_mode`, `routing_requested_model_key`, `routing_policy`, `routing_reason`, `routing_candidate_count`, `routing_eligible_count`, `routing_estimated_micro_usd`, `routing_budget_snapshot_micro_usd` and `routing_policy_version`. The selected model and the registry version are the existing `model_key` and `registry_version`.
  - **Migration `7a1c4e9b2d60`:**
    - Existing rows become `routing_status = 'unavailable'` with every routing column NULL. The column default is then dropped.
    - `routing_shape`, checked for every row: an unavailable row carries no routing columns. A recorded row carries a complete, consistent decision: a manual one names the selected model and no policy or snapshot; an automatic one names an allowed policy and no requested model; only `budget.aware` has a snapshot; the eligible count lies between 1 and the candidate count.
    - `routing_recorded`: every row created after the migration (by the server-set `created_at` or `recorded_at`) must be `recorded`. The migration's transaction time is the fixed cutoff.
    - The upgrade refuses while any attempt is not finished, so no Block 3.6 attempt can later need an unrouted usage record.
  - **Privileges:**
    - The runtime role's `UPDATE` on `chat_attempts` is narrowed to the lifecycle columns (`state`, `outcome`, `error_code`, `claimed_at`, `finished_at`), so attribution and routing metadata cannot be rewritten.
    - **Correction (Task 3.7.3, migration `8b2d5f0a3c71`):** the runtime role's `INSERT` on both tables is column-level, on exactly the columns the application writes. It cannot supply `created_at` or `recorded_at`, so the creation timestamp the cutoff judges is always server-set and a row cannot be backdated past it. A new attempt also cannot be inserted with `outcome`, `error_code`, `claimed_at` or `finished_at` already set.
    - `llm_usage_records` stays insert-only.
    - A later revision that adds an application-written column must grant `INSERT` on it.
  - **Telemetry boundary:** telemetry stores routing as plain values (`RoutingRecord`) and does not import the LLM infrastructure.
- **Rationale:** an explicit `unavailable` status keeps history honest. A database constraint makes completeness independent of application code.
- **Alternatives:**
  - Backfilling the old rows with a "manual" decision: rejected, it would fabricate history.
  - A `NOT VALID` constraint: rejected, its reflection breaks `alembic check`.
  - A trigger: more code for the same rule.
- **Guarantees:**
  - existing rows and their values are unchanged;
  - a new row without complete routing metadata is rejected by the database;
  - retries and recovery records carry the run's decision.
- **Limitations:**
  - The cutoff relies on server-set timestamps. Since `8b2d5f0a3c71` the runtime role cannot set them; the table owner (`aiel_migrator`) still can, like any owner-level change (I11).
  - Insert-only and column privileges are not immutability against the table owner (I11).
  - There is no retention policy yet (Stage 10).
- **Evidence:**
  - `test_routed_admission_records_the_decision_on_attempts_and_usage`;
  - `test_the_database_rejects_new_rows_without_complete_routing_metadata` (five invalid shapes);
  - `test_runtime_role_cannot_rewrite_attempt_attribution_or_routing`;
  - `test_routing_migration_preserves_block_36_rows_as_unavailable` (values unchanged, default dropped, downgrade restores);
  - `test_routing_migration_refuses_while_an_attempt_is_in_flight`;
  - the development database migration (Project Status);
  - `test_runtime_role_cannot_insert_unrouted_rows_by_backdating` (a backdated unrouted row is refused by privilege, `42501`; without the timestamp it is refused by the constraint, `23514`, for both tables) and `test_runtime_role_cannot_insert_lifecycle_results`;
  - effective privileges checked with `has_column_privilege` in `test_tables_owner_and_runtime_privileges` and on the development database;
  - mutation checks: writing attempts without routing metadata, restoring table-wide `UPDATE`, moving the cutoff into the future, and keeping table-wide `INSERT` are each caught.

**R8 — Snapshot, reservation and retries**

- **Problem:** `budget.aware` needs a budget view without making it authoritative. A failed reservation must not lead to a different model, and retries must not re-route.
- **Decision:**
  - `route()` reads Identity's `remaining_budget` for `budget.aware` only. It takes the smallest remainder across the principal's scopes, in a short read transaction released before routing.
  - Quota consumption and the reservation stay in admission's single transaction.
  - A reservation refusal raises `BudgetExceededError` to the caller. The executor never routes again and never substitutes a model.
  - A retry reuses the run's verified decision and model. Its estimate and reservation are recomputed by the admission plan, and the existing retry predicate (I8) is unchanged.
- **Guarantees:**
  - a routing refusal consumes no quota;
  - a stale snapshot cannot admit more than the ledger allows;
  - all attempts of a run share one routing record.
- **Limitations:** the snapshot is not locked and may be stale by design (D13).
- **Evidence:**
  - `test_routing_refusals_consume_no_quota_and_write_nothing`;
  - `test_a_stale_snapshot_is_refused_by_the_reservation_without_rerouting` (one replay, no further routing, no attempt for another model);
  - `test_retries_reuse_the_routing_decision_and_recompute_the_reservation`;
  - `test_recovery_records_keep_the_routing_decision`;
  - the existing Block 3.6 concurrency, settlement and recovery tests, all passing through the routed path.

**R9 — API trust boundary for routing (requirement for Block 3.8)**

- **Problem:** `ChatExecutor.admit()` accepts a `RoutingDecision`, and replay (R6) cannot tell a decision the server made from one a client composed. If an HTTP client could submit a decision, a budget snapshot or other routing fields, it could steer routing within the eligible models and pollute the routing record.
- **Decision:**
  - **What a client may send:** only a selection: a model key for manual selection, or a policy name for automatic routing. Both are untrusted input, validated against the registry and the policy table.
  - **What a client may never supply** as trusted values: a `RoutingDecision` or any of its fields, a budget snapshot, a routing reason, candidate or eligible counts, an estimate, an authoritative cost or reservation amount, a registry version or a policy version.
  - **Server-side flow:** the request handler resolves the principal server-side, calls `ChatExecutor.route()` itself, which reads the snapshot itself for `budget.aware`, and passes that decision to `admit()` in the same request. Decisions are not stored between requests.
- **Rationale:** routing inputs that affect cost and audit records are server facts. Keeping them out of the API keeps replay a sufficient consistency check, without signing or extra storage.
- **Guarantees (once verified in Block 3.8):** the only routing input a client controls is the selection, and every admission's decision is produced by the server in the same request.
- **Limitations:** this is accepted design. Until Block 3.8, `admit()` is called only by trusted application code: integration tests and the inference harness.
- **Verification required in Block 3.8:**
  - the run-creation request schema accepts only the selection fields and rejects unknown fields (`extra="forbid"`);
  - negative API tests show that a request carrying decision fields, a snapshot, a reason, an estimate or versions is rejected, or cannot change the persisted decision;
  - a test shows that the persisted routing record equals the server's own `route()` result;
  - the generated contract exposes no routing-decision input type.

### Block 3.8 implementation record

Status: the Block 3.8 design was approved 2026-12-18, with decisions 1–13 and clarifications A–H. Task 3.8.1 (C1–C4) is implemented and approved; Task 3.8.2 (C5–C7) is implemented and approved; Task 3.8.3 (streaming and finalization; C12–C14) is implemented and accepted (commit `b4686b4`); Task 3.8.4 (C8–C11: run status, cancellation, stale-run recovery and the usage projection) is implemented and accepted (commit `df90adc`); Task 3.8.5 (C15: closure verification) is complete and Block 3.8 awaits Architect acceptance. Their accepted requirements are listed at the end of this record.

Code (Task 3.8.1):

- `app/modules/conversations/api.py`: conversation endpoints, the chat error envelope and its handlers;
- `app/modules/conversations/infrastructure/conversations.py`: owner-scoped data access;
- `app/modules/conversations/infrastructure/models.py`: `Conversation`, `ChatRun`, `ChatMessage`;
- `app/modules/identity/dependencies.py`: `get_chat_principal`, `CurrentChatPrincipal`;
- migration `9c3e6a1b4d82`.

Tests: `tests/integration/test_conversations.py`, `tests/unit/test_conversations_api.py`, `packages/api-contract/test/conversations.contract.test.ts`.

**C1 — One principal dependency and one error envelope for chat**

- **Problem:** private users and demo visitors use the same chat paths (D14). Chat errors need stable, machine-readable codes without leaking submitted values.
- **Decision:**
  - **Principal:** `CurrentChatPrincipal` accepts exactly one `Authorization` header.
    - `Bearer` takes the existing private path, with the same `401`/`503` semantics; `Demo` takes the existing demo path.
    - No credentials, several headers or any other scheme are refused with `401` and the challenge `Bearer, Demo`. Nothing falls back from one scheme to the other.
    - In OpenAPI the two security schemes are alternatives.
  - **Error envelope:** chat endpoints answer `{"error": {"code", "message", "retry_after"?, "run_id"?, "fields"?}}` with `Cache-Control: no-store`.
    - On chat paths, validation errors report field locations only (`invalid_request`), never the submitted values. Other paths keep FastAPI's default.
    - Authentication failures keep Identity's own responses, and database failures keep the generic `500`.
- **Status mapping (decision 2):**
  - routing and admission refusals: `422`;
  - quota and budget: `429` with `Retry-After`;
  - conflicts: `409`;
  - oversized messages or requests: `413`;
  - an unconfigured provider: `503`.

  Task 3.8.1 uses `404 conversation_not_found`, `422 invalid_request`/`invalid_cursor` and `429 quota_exceeded`.
- **Alternatives:** separate private and demo paths (rejected in D14); reusing FastAPI's validation body, which echoes input values.
- **Guarantees:** ownership always comes from the server-side principal; error bodies contain codes, fixed messages and field locations only.
- **Limitations:** the envelope applies to chat endpoints only; the identity endpoints keep their documented format.
- **Evidence:**
  - `test_missing_malformed_or_ambiguous_credentials_are_rejected` (including two `Authorization` headers);
  - `test_errors_never_echo_submitted_values`;
  - unit tests of the envelope and handlers;
  - mutation checks: an unknown scheme falling back to the demo path, and chat validation echoing values, are each caught.

**C2 — Persistence model, ownership and relationships**

- **Problem:** conversations, runs and messages need one owner, consistent relationships and protection against rewriting. The existing `chat_attempts.run_id` values of the Block 3.6 verification have no run.
- **Decision:**
  - **`conversations` (`owner_kind`, `owner_id`):** ownership is stated only here. Runs and messages reach it through their conversation, so ownership is never duplicated inconsistently.
  - **`chat_runs`:** linked to its conversation by foreign key.
    - Uniqueness: `UNIQUE (conversation_id, client_request_id)` for idempotency, and a partial unique index allowing one `admitted` or `streaming` run per conversation.
    - The status starts as `admitted`; the runtime role cannot insert `status`.
    - Checks keep terminal states complete: `finished_at`, and a cancel code for a cancelled run.
    - The selection shape is checked: a manual selection names a model, an automatic one a policy.
    - `context_through_position` records the context's last message, for clarification B.
  - **`chat_messages`:**
    - The composite foreign key `(run_id, conversation_id)` keeps a message in its run's conversation.
    - `UNIQUE (run_id, role)`: one user message and at most one assistant message per run.
    - `UNIQUE (conversation_id, position)`: deterministic order.
    - A user message is always `complete`.
    - No circular foreign keys: runs do not reference messages.
  - **Routing:** the run's routing record lives on its attempts (R7, one record per run); it is not repeated on `chat_runs`.
  - **`chat_attempts.run_id` (decision 3, clarification C):** deliberately has no foreign key. The 17 verification attempts and the isolated harness keep their run IDs. The application creates the run and attempt 1 in one transaction (Task 3.8.2).
  - **Runtime privileges (migration `9c3e6a1b4d82`):** `SELECT`, plus column-level `INSERT` without server-set timestamps on all three tables. On `chat_runs`, column-level `UPDATE` of the lifecycle columns only. No `DELETE` or `TRUNCATE`.
- **Rationale:** a single statement of ownership cannot disagree with itself. Composite keys enforce relationships without circular references. Column grants keep timestamps and history server-controlled.
- **Alternatives:**
  - owner columns on runs and messages (duplicated ownership);
  - `chat_runs.user_message_id`/`assistant_message_id` (circular foreign keys);
  - a `NOT VALID` foreign key from attempts (reflection problems, as in R7);
  - placeholder runs for the old attempts (fabricated history).
- **Guarantees:** the database rejects:
  - a message in another conversation than its run;
  - a second active run in a conversation;
  - a second user message for a run, or a duplicate position;
  - an inconsistent terminal state or selection;
  - runtime rewrites and deletions.
- **Limitations:**
  - **No database referential integrity between attempts and runs:** a bug could write an attempt whose `run_id` matches no run. Integration tests (Task 3.8.2) and owner review are the controls.
  - Insert-only is not immutability against the table owner.
- **Evidence:**
  - `test_tables_owner_privileges_and_no_drift` (effective table and column grants; `alembic check`);
  - `test_runtime_role_cannot_rewrite_or_remove_conversation_data` (10 statements, `42501`);
  - `test_relationships_and_run_states_are_enforced` (8 violations);
  - the existing migration-preservation test now upgrades through `9c3e6a1b4d82`, with existing attempts unchanged;
  - development database migration (Project Status);
  - mutation check: keeping the default table-wide privileges is caught.

**C3 — Bounded conversation API and creation limits**

- **Problem:** listing and detail must stay bounded for long-lived owners. Creating conversations costs no provider call, so the LLM quotas do not protect it.
- **Decision:**
  - **Listing:** `GET /conversations` uses keyset pagination over `(created_at, id)` descending. `limit` is 1–50, default 20; the cursor is opaque (base64url), and a malformed one is `invalid_cursor`.
  - **Detail:** `GET /conversations/{id}` returns at most `limit` (1–100, default 50) messages before `before` (a position), oldest first within the page. `next_before` gives the older page. It also returns summaries of only the runs those messages belong to (status, terminal code, selection, routed model and reason; never budget or routing internals).
  - **Creation quota:** `POST /conversations` consumes one `conversation_create` unit from Identity's quota counters in the insert's transaction:
    - private: 30 per hour and 200 per day;
    - demo: 3 per 10 minutes, 5 per session lifetime and 200 per day across all demo sessions.

    All limits are configurable `AIEL_CHAT_*` settings. A refusal rolls back, records one bounded `quota.exceeded` audit event per window, and answers `429` with `Retry-After`.
- **Rationale:** keyset paging is stable under concurrent inserts, and positions are unique. The quota reuses an existing, audited mechanism.
- **Alternatives:** offset paging (unstable and costly); an unbounded detail response; a separate rate limiter (new infrastructure).
- **Guarantees:**
  - every response is bounded;
  - ties are broken deterministically by ID;
  - a refused creation writes no conversation.
- **Limitations:**
  - Conversation listing and reads are not rate-limited (Stage 10 platform limits).
  - The demo-wide daily limit can be exhausted by one caller (availability, not cost), as with issuance (Block 2.6).
  - Request-body size limits arrive with the first endpoint that takes a body (Task 3.8.2; clarification D).
- **Evidence:**
  - `test_conversation_list_pages_are_stable_with_equal_timestamps`;
  - `test_conversation_detail_pages_messages_and_bounds_run_summaries`;
  - `test_conversation_creation_is_rate_limited_per_principal`;
  - `test_private_and_demo_callers_create_and_list_their_own_conversations`;
  - `test_other_owners_conversations_are_not_found` (two users, two demo sessions, demo versus private, unknown ID; `404` without content);
  - mutation check: a detail lookup that ignores the owner is caught.

**C4 — Message persistence, integrity and confidentiality (decision 12, clarification E)**

- **Decision:** message content is stored as plaintext in PostgreSQL, for the current development scope.
- **Integrity** comes from privileges: insert-only messages, column grants and server-set timestamps.
- **Confidentiality** relies only on database access control: the runtime role and the database's own access. There is no column encryption.
- **Stage 10 requirements:**
  - retention and deletion of conversations, runs, messages, attempts and usage records;
  - protection of backups, which contain message content: the local backups under `.local/` are developer-only;
  - deployment access controls, including who may read the tables;
  - encryption at rest provided by the platform.
- **Verification** uses synthetic data only.
- **Limitations:** anyone with database or backup access can read message content. Demo content is stored like private content.

Code (Task 3.8.2):

- `app/modules/conversations/runs.py`: `ChatRunAdmission` (snapshot, routing, admission), the request fingerprint and context assembly;
- `app/modules/conversations/infrastructure/runs.py`: the owner lock, the run and message inserts and the context query;
- `app/modules/conversations/prompts.py`: the versioned system prompt;
- `app/modules/conversations/api.py`: `RunCreateRequest`, `ChatRequestBodyLimit` and the refusal mapping;
- `app/modules/conversations/execution.py`: the admission prelude and the provider check;
- `app/infrastructure/llm/gateway.py`: `LLMGateway.is_configured`.

Tests: `tests/integration/test_chat_runs.py`, `tests/unit/test_chat_run_admission.py`.

**C5 — Run request contract and bounded request bodies (R9; clarifications D and G)**

- **Problem:** the run request is the first chat body. It must accept only what a client may decide, and it must be bounded before the JSON parser sees it, also without a reliable `Content-Length`.
- **Decision:**
  - **Contract (`RunCreateRequest`):** `client_request_id` (UUID), `message` (1–65,536 characters) and a `selection` discriminated by `mode`: `{"mode": "manual", "model_key"}` or `{"mode": "automatic", "policy"}` with the three named policies. `extra="forbid"` applies to the request and to each selection variant, so a routing decision, snapshot, reason, estimate, version, owner, position or any other server data is refused as `422 invalid_request` (R9).
  - **Message limits (decision 7, D11):** the message's UTF-8 size is checked per principal kind before any database access: `AIEL_CHAT_PRIVATE_MESSAGE_MAX_BYTES` (16,384) and `AIEL_CHAT_DEMO_MESSAGE_MAX_BYTES` (2,048), answering `413 message_too_large`. The character limit of the schema is only an outer bound.
  - **Body limit (`ChatRequestBodyLimit`, ASGI middleware):** for `POST`, `PUT` and `PATCH` on chat paths, a declared `Content-Length` above `AIEL_CHAT_MAX_REQUEST_BYTES` (default 131,072), a non-numeric one or several are refused with `413 request_too_large` before any body byte is read. Without a declared length (chunked transfer), received bytes are counted and reading stops with `413` as soon as the limit is passed. The default leaves room for a maximal private message written entirely with JSON `\uXXXX` escapes (6 × 16 KiB).
  - **Status mapping:** `refusal_error` maps admission refusals to the approved statuses (C1); unknown codes are `422`.
  - **No public run endpoint yet:** `POST /api/v1/conversations/{id}/runs` is registered with streaming in Task 3.8.3. Until then no endpoint admits a run that nothing executes, and the contract is unchanged. The use case is tested directly.
- **Alternatives:** a reverse-proxy limit only (absent in development, Stage 10); reading the whole body and checking its length (memory is spent first); a per-route dependency (runs after the body is parsed).
- **Guarantees:** the parser never receives more than the limit on a chat path; a refusal echoes nothing; R9 holds at every nesting level.
- **Limitations:** the limit applies per request, not per connection or client (platform limits, Stage 10). The routes of Tasks 3.8.3–3.8.4 inherit it by path.

**C6 — Idempotency, owner lock and concurrency limits (decision 4; clarification B)**

- **Problem:** retries and concurrent submissions must not create extra messages, attempts, quota units or reservations, and conflicting constraints must resolve deterministically.
- **Decision:**
  - **Fingerprint (D14):** SHA-256 of canonical JSON (sorted keys, no whitespace, UTF-8, message exactly as submitted) of a format version, the principal kind and ID, the conversation, the message and the selection (mode, model key, policy). The client request ID is the key and is not part of it. The request has no execution options yet.
  - **Snapshot:** one short `REPEATABLE READ`, read-only transaction checks ownership (`404 conversation_not_found`), resolves an existing key at once, and reads the last message position and the context. No lock is held while routing.
  - **Transaction 1:** the admission prelude first takes `pg_advisory_xact_lock` on the owner (`private` user or `demo` session, in a namespace of its own), then re-checks in this fixed order:
    1. the key: the same fingerprint is `409 run_exists` with the run ID; a different one is `422 idempotency_key_reused`;
    2. an active run in the conversation: `409 run_in_progress`;
    3. the owner's active runs (`admitted` or `streaming`) against `AIEL_CHAT_PRIVATE_ACTIVE_RUNS_PER_USER` (2) or `AIEL_CHAT_DEMO_ACTIVE_RUNS_PER_SESSION` (1): `409 run_limit_reached`;
    4. the context boundary (C7).
  - **Backstop:** a uniqueness violation that still occurs is mapped after the rollback, idempotency first (the key's run decides), then `run_in_progress` or `conversation_changed`.
  - **Lock order:** owner lock; run and message rows; quota counters; the attempt; budget windows in Identity's fixed order. No provider call or routing happens inside a transaction.
- **Rationale:** one lock per owner serializes exactly the admissions that share a limit (a conversation belongs to one owner), so a count is exact without table locks. A hash collision only serializes two unrelated owners.
- **Alternatives:** `SERIALIZABLE` transactions with retries (retry handling across quota and budget writes); a counter row per owner (another table, and drift on crashes); relying on the unique constraints only (no deterministic precedence and no owner limit).
- **Guarantees:** a key admits at most one run; concurrent duplicates write nothing extra; the owner limits hold under concurrency; precedence is idempotency, then the conversation's active run, then the owner limit, then the context.
- **Limitations:** a run left `admitted` or `streaming` by a crashed process counts against the limits until recovery (Task 3.8.4). Until Task 3.8.3, admitted runs are not executed (no route exists).

**C7 — Context assembly and atomic admission (decisions 5, 6 and 13; clarifications B and H)**

- **Problem:** the context sent to the model must be reproducible, bounded and consistent with what admission checks, and admission must be all-or-nothing.
- **Decision:**
  - **Prompt (D18):** `chat.llm_only.v1` (`prompts.py`), a repository-versioned system prompt without secrets. Its version is stored on the run (`prompt_version`); changing the text requires a new version.
  - **Context:** only completed exchanges: the user message and the `complete` assistant message of a `completed` run. Failed and cancelled runs and `incomplete` messages are excluded. Whole exchanges are taken newest first while their content fits the assembled-input cap (`max_input_bytes` of the principal's kind, minus the system prompt and the new message, in the same UTF-8 measure admission uses); the first exchange that does not fit ends the history, so the oldest are dropped first and nothing is skipped. The request is the system prompt, those exchanges oldest first, then the new message.
  - **Boundary:** `context_through_position` is the conversation's last message position in the snapshot. In transaction 1, under the owner lock, any newer message refuses the admission with `409 conversation_changed` (new code); the client may submit again. The user message takes the next position.
  - **Routing and replay:** `ChatExecutor.route` routes the assembled request; `ChatExecutor.admit` verifies the decision by replay (R6) unchanged. The snapshot, routing and admission use one request object.
  - **Provider availability (H):** `admit` refuses `503 provider_not_configured` after replay and before any write when the gateway has no adapter for the decided model's provider. Automatic routing does not substitute another provider. The gateway keeps its own refusal.
  - **Atomicity:** the prelude inserts the run (`admitted`, the attempt's deadline) and the user message; the executor then consumes the run quota, inserts attempt 1 and reserves the budget, all in transaction 1. Any refusal or error rolls back all of it.
  - **Attempt association (C2):** the prelude refuses an attempt that is not attempt 1 of the new run. Retries keep the run ID and the routing record of attempt 1 (R7).
- **Alternatives:** truncating inside an exchange (incoherent context); a token-based budget (the byte measure is admission's own); refusing over-long histories (the conversation would become unusable); routing inside transaction 1 (a lock held across a pure but non-trivial step, with no gain).
- **Guarantees:** a refused admission leaves no run, message, attempt, quota unit or reservation; the context never includes a message newer than its boundary or one from an unfinished run.
- **Limitations:** older exchanges are dropped silently (the client sees the boundary only through the run); there is no summarization (Stage 7 or later).
- **Evidence (C5–C7):** see Project Status, Task 3.8.2.

Code (Task 3.8.4):

- `app/modules/conversations/api.py`: `GET /chat/runs/{run_id}` and `POST /chat/runs/{run_id}/cancel`;
- `app/modules/conversations/execution.py`: `ChatExecutor.recover_runs`, the retry's run check;
- `app/modules/conversations/infrastructure/runs.py` and `attempts.py`: stale-run candidates, the run lock, owner-scoped status reads, the cancel update, and per-run attempt recovery;
- migration `f8de71c2b409` (the view `chat_run_usage`).

**C8 — Run status read and idempotent cancellation (D14)**

- **Decision:**
  - **Status:** `GET /api/v1/chat/runs/{run_id}` returns the persisted state in one `REPEATABLE READ`, read-only snapshot: status and terminal code, the assistant message (`complete`, or the `incomplete` partial text), the routing decision of attempt 1, the final attempt's recorded usage and `cost_exceeded_reservation` (any attempt's charge above its reservation). Usage that was never recorded is `null`, and unknown token counts are `null`, never zero. No amount, estimate, version or ledger detail is exposed.
  - **Ownership:** a run is read through its conversation's owner. An unknown and a foreign run give the same `404 run_not_found`, for private and demo callers alike.
  - **Cancel:** `POST …/cancel` answers `202` for every owned run. It sets `cancel_requested_at` once, only on an `admitted` or `streaming` run (`UPDATE … WHERE status IN (…) AND cancel_requested_at IS NULL`), and never touches a terminal run, its timestamp or its outcome. It settles nothing: the executing task sees the flag within its 1-second check and cancels (D14, I9).
- **Guarantees:** repeated and concurrent requests change nothing after the first; cancelling a completed run leaves it as it was.
- **Limitations:** a cancel reaches a run whose executor is gone only through recovery. Detection latency is the 1-second check plus the query, as designed; it was not measured.
- **Evidence:** `test_the_status_is_the_persisted_record_…`, `test_unknown_and_foreign_runs_are_the_same_404`, `test_cancel_is_idempotent_set_once_and_settles_nothing`, `test_concurrent_cancellation_is_harmless`, `test_cancel_after_completion_changes_nothing`.

**C9 — Stale-run recovery and its triggers (D14, I10)**

- **Decision:**
  - **Predicate:** a run is stale only if it is `admitted` or `streaming`, the database clock is past `deadline_at` plus 5 minutes **and** its heartbeat is older than 60 seconds. A null heartbeat belongs to a run that never started and counts as old.
  - **Procedure:** candidates are selected without locks (bounded, oldest deadline first); each run is then recovered in its own transaction that re-checks all three conditions under `FOR UPDATE SKIP LOCKED` on the run row. In that one transaction its never-claimed attempts expire and release, its claimed unfinished attempts are recovered and settled as estimated at the full reservation with a `recovery` usage record (I10), attempts already finished are left alone, and the run becomes `failed` (`interrupted`). A run between attempts has no open attempt and is only closed. No message and no usage are invented, and no provider request is ever made.
  - **Attached attempts:** attempt-only recovery (`recover_stale`) now skips attempts that belong to a chat run, so it cannot bypass the run's heartbeat and lock protocol; the standalone attempts of the Block 3.6 verification keep that path.
  - **Triggers (no worker, no loop):** a read of the run (owner-checked first), a new submission in its conversation (after the idempotency, ownership and context decisions of admission, before transaction 1), and one startup sweep of at most 50 runs within 5 seconds. A database that is down, or a sweep that is too slow, is logged and does not stop startup or `/health`.
  - **Concurrency:** lock order is the run row, then its attempts, then the ledger, for the claim, retry admission, finalization and recovery alike. A retry may be authorized only after locking an active run inside its deadline; the claim refuses a terminal or foreign run.
  - **Late usage:** a finalizer that loses the conditional transition changes neither status nor messages and reconciles authoritative usage once (D7, I6).
- **Guarantees:** recovery repeated, or racing a finalization, charges, settles and writes once; a failure rolls the run's transaction back whole; fresh heartbeats, unexpired deadlines and terminal runs are untouched.
- **Limitations:** clock skew affects the grace periods (the database clock decides). A process killed while it holds a shielded finalization is recovered like any crash.
- **Evidence:** `test_a_stale_run_that_never_started_…`, `test_a_stale_streaming_run_settles_…`, `test_runs_that_are_not_stale_are_left_alone`, `test_a_run_that_crashed_between_attempts_…`, `test_recovery_is_bounded_…`, `test_a_persistence_failure_rolls_the_recovery_back_whole`, `test_late_authoritative_usage_reconciles_once_…`, `test_attempt_only_recovery_cannot_bypass_the_run_protocol`, the retry and trigger tests, `test_startup_recovers_at_most_fifty_runs_…` and the startup unit tests.

**C10 — A narrow usage projection instead of reading the history (I11)**

- **Problem:** the status endpoint reports usage, but I11 makes `llm_usage_records` unreadable for the runtime role.
- **Decision:** one read-only view, `chat_run_usage` (migration `f8de71c2b409`, reversible), runs with its owner's privileges (no `SECURITY DEFINER` function). The runtime role receives `SELECT` on the view only: no grant on the history table, none for `PUBLIC`, and nothing writable.
  - **Rows:** only attempts of actual chat runs (an inner join to `chat_runs`), so the standalone attempts of the inference verification are excluded.
  - **One effective record per attempt:** `reconciliation` over `finalization` over `recovery`, chosen deterministically; records are never summed.
  - **Fields:** attribution (attempt, run, number, principal kind, model), usage basis, token counts (null when unknown) and `exceeded_reservation` (charge above reservation). No amounts, estimates, versions, provider request IDs or routing internals.
  - **Scoping:** by the application's owner-scoped queries, which reach the view only through a run of the caller's conversation.
- **Alternatives:** a column grant on the history table (rejected: widens I11); a `SECURITY DEFINER` function (rejected by the task and by least privilege); copying usage onto `chat_attempts` (rewrites an insert-only design).
- **Guarantees:** the runtime role still cannot read, update or delete the history; the view cannot be written through.
- **Limitations:** the view is not owner-scoped by itself: a future caller must scope it as the status endpoint does. Insert-only for the runtime role is not immutability against the table owner (I11).
- **Evidence:** `test_the_runtime_role_reads_the_projection_but_never_the_history`, `test_the_projection_exposes_only_safe_fields`, `test_the_projection_covers_chat_runs_only_and_never_sums_history`, the reconciliation test of C9 and `test_the_usage_projection_is_created_and_removed_reversibly`.

**C11 — Task 3.8.3 hosted verification (owner evidence)**

Commit `b4686b4`, CI run #35 and Dependency Graph run #11 were reported successful by the owner. No further CI detail is recorded here.

**C12 — Request-scoped SSE execution and atomic finalization (Task 3.8.3; D9, D14, requirements A and F; recorded at Block 3.8 closure)**

- **Decision:**
  - **Request scope:** `POST /conversations/{id}/runs` completes admission before any response header and then returns `RunEventResponse`, an ASGI response (not a generator behind `StreamingResponse`: a generator that is never iterated, or is suspended in a blocked `send`, can neither enforce a deadline nor clean up). It owns three tasks it creates, supervises and awaits (producer, sender, supervisor), a bounded queue (16 frames, deltas split at 4,096 characters), no detached execution and no background worker. The response start is sent by the sender task, under the same supervision.
  - **Supervision independent of the client:** the supervisor enforces the run deadline, the cancel flag (one short read at most once a second, as its own task), the heartbeat (every 10 s) and the client's disconnect; a blocked send or a slow check cannot postpone them. To stop a run it records the reason on the run's binding and cancels the producer, whose executor finalizes in a shielded transaction. The earliest due check goes first, so cancel checks cannot starve the heartbeat, and no wait is shortened by an interval that cannot be served yet.
  - **Atomic finalization:** the last attempt's transaction 2 carries the conditional run transition, the assistant message (`complete`, or the partial text as `incomplete`, bounded), the attempt, the usage record and the settlement; it is retried once. The terminal event is built only from the committed state; one terminal frame is offered for at most 5 s (best effort). A finalization that fails twice closes the stream without a terminal event and leaves the run to recovery (C9). A finalizer that loses the transition settles idempotently and writes no message.
  - **Claim and cancellation:** the claim locks the run row first and refuses a terminal or foreign run; it runs shielded, and a cancellation or an error with an unknown commit is resolved from the durable attempt state (never claimed: closed unclaimed and released at any time, also past its deadline; claimed: finalized as not sent). A retry that cannot be admitted, or is cancelled between attempts, closes the run from persisted state. A client already gone before the first iteration causes no provider request.
- **Alternatives:** `StreamingResponse` with a generator (rejected: no supervision when suspended); a background task per run (rejected: D14 forbids a background platform); an unbounded queue (rejected: requirement A).
- **Guarantees:** deadlines and disconnects are enforced under blocked sends, blocked headers and hung checks; at most one terminal event, after its commit; nothing outlives the request; no transaction spans provider I/O.
- **Limitations:** delivery is best effort; the persisted run is authoritative. A process killed mid-run is recovered by C9, not by the request. Other servers and proxies (buffering) were not exercised; Uvicorn on loopback was.
- **Evidence:** the streaming unit tests (hand-driven ASGI connection) and the PostgreSQL integration tests of Tasks 3.8.3 and the fixes (success with the database read at the moment the terminal frame is sent; disconnect before the first iteration and during a pending read; blocked sends and headers; finalization rollback and retry; duplicate settlement), three tests on a real Uvicorn server (chunked limit, a client that never reads, a client that disconnects), and the supervision-scheduling regression tests.

**C13 — Production adapter composition and SDK isolation (Task 3.8.3 fix; D1, D19)**

- **Decision:** the adapter modules own lifecycle factories (`open_openai_adapter`, `open_anthropic_adapter`) that construct a client only for a configured key and register its `close` on the composition root's `AsyncExitStack`, so clients close on shutdown and after a partial startup failure; nothing is sent at startup. An injected mapping (also an empty one) replaces them. The Import Linter contract `provider-sdks-in-adapters` exempts exactly the two edges `app.main_api → …openai_adapter` and `… → …anthropic_adapter`; direct SDK imports anywhere else, including in `app.main_api`, and every other indirect path stay forbidden (shown by running the linter on deliberately broken copies). The catalog's models stay disabled until verified; model eligibility and the private-data gates are unchanged.
- **Alternatives:** disabling indirect-import enforcement (rejected); building clients outside the application package (rejected: production startup needs them).
- **Limitations:** a real provider request through the composed application was verified once per provider (C15), with the catalog's enablement made in memory only.

**C14 — SSE representation in OpenAPI 3.1 (Task 3.8.3 fix)**

- **Decision:** the document is OpenAPI 3.1.0, which has no `itemSchema` (3.2). The 200 response of the run route is published as `text/event-stream` whose schema is the named union `RunEventUnion` (the JSON of one event, discriminated by `type`; `event` is the envelope's `type`, `data` its JSON). The event models are ordinary components, so generated clients type them; refusals stay JSON. The contract is regenerated with the existing generator.
- **Limitations:** the schema describes one event, not the framing of the byte stream; the framing is the SSE standard.

**C15 — Block 3.8 closure verification (Task 3.8.5)**

- **Real providers (owner-approved: one OpenAI and one Anthropic request, 50,000 micro-USD combined, synthetic prompt):** the composed application (production adapter factories behind a guard that lets at most one request per provider leave the process) was served by a real Uvicorn on loopback over a disposable database, with only `gpt-6-luna` and `claude-haiku-5-5` enabled in memory, a 64-token output cap and ledger budgets of 50,000 micro-USD. The combined worst-case reservation was 234 micro-USD. Both manual-selection runs completed: events `run.started`, deltas, `run.completed` (the Anthropic stream also `usage.updated`), one terminal event each; the requested and actual model were equal; the assistant message was persisted `complete`; usage was provider-reported (Luna 73 input and 5 output tokens, Haiku 105 and 4); calculated cost 10 and 13 micro-USD (23 combined); both reservations `settled`, none outstanding; two attempts, no retry. Application-side accounting only: provider billing was not verified.
- **Cancellation latency (controlled provider, real Uvicorn, production 1-second check):** ten cancels spread over the polling interval, measured from the accepted request to the terminal event read by the client: minimum 0.06 s, median 0.63 s, maximum 1.01 s; to the persisted terminal status (polled): median 0.64 s, maximum 1.03 s. Each run ended `cancelled (cancel_requested)`, its reservation `settled_estimated`, the provider stream closed, no task leaked. These are observations of ten samples on one machine; the guaranteed bound is the design's one-second check plus query and finalization time, not the observed maximum.
- **Protocol guarantees against D14:** verified by the tests cited in C12 and C8–C9 (ordering, one terminal event after commit, no replay, deltas provisional, disconnect and cancel semantics, deadline, recovery predicates); the generated contract carries the typed union.
- **R9:** unknown fields are refused at every level (`additionalProperties: false` in the contract; HTTP tests at each nesting level, over ASGI and over a real socket, with no echo and nothing written).
- **E2E profile:** passed. Hosted CI #37 was reported successful by the owner (3 min 38 s); its jobs were not individually inspected.

**Accepted requirements for Tasks 3.8.3–3.8.4** (recorded at approval, implemented in their tasks; B, D, G and H are implemented by C5–C7):

- **A — Streaming, backpressure and cancellation (3.8.3):**
  - Deadlines, cancellation checks and cleanup must not depend on the client consuming events.
  - Blocked sends, suspended generators, pending provider reads and disconnects before the first iteration must all be handled.
  - The actual ASGI and Starlette behaviour must be verified.
  - No detached execution, no unbounded queues.
  - Cancellation latency is stated no stronger than measured.
- **B — Admission and context consistency (3.8.2):**
  - The context is assembled up to `context_through_position`. Transaction 1 rechecks, under the owner's transaction-scoped advisory lock, that no newer message exists, and refuses otherwise.
  - The lock order is fixed (owner lock, then quota, attempt and budget rows).
  - Duplicate requests resolve by idempotency first: after a uniqueness conflict, the run with the same `client_request_id` decides `run_exists` or `idempotency_key_reused` before `run_in_progress`.
- **D — Request bodies (3.8.2):** chat request bodies are bounded before full parsing, not only by field validation.
- **F — SSE delivery (3.8.3):**
  - One authoritative persisted terminal state, at most one terminal event per stream, and no guarantee of delivery.
  - No terminal event before its commit; on a finalization failure the stream closes and recovery decides.
  - Recovery coordinates run, attempt, usage and settlement without duplicates.
  - The event union is published in OpenAPI as `text/event-stream`, not as JSON.
- **G — Trust boundary (3.8.2):** `extra="forbid"` on the run request and on each selection variant, plus R9.
- **H — Provider availability (3.8.2):** `provider_not_configured` is detected before admission and before response headers, with no substitution.

### Conversation management record (Workspace extension, 2026-12-23)

Status: implemented as a separate Workspace extension after Stage 3 (it does not reopen Stage 3 or Block 3.9); pending Architect review.

- **M1 — Logical deletion.** `DELETE /api/v1/conversations/{id}` sets `conversations.deleted_at` and answers `204`. Nothing is physically removed or cascaded: messages, runs, attempts, usage records, budget reservations and windows, and quota counters are untouched, and no quota or budget is refunded. There is no restore feature and no automatic cancellation of a run. Physical retention and erasure remain a Stage 10 decision; the interface tells the user that deletion removes the chat from the workspace but does not erase retained records.
- **M2 — Visibility.** A deleted conversation is indistinguishable from an unknown or foreign one: the same `404` `conversation_not_found` for read, rename, delete and run submission, and the same `run_not_found` for the status and cancel endpoints of its runs. It is absent from the list. Internal paths (run recovery, finalization, settlement, accounting) do not join on deletion state and keep working.
- **M3 — Active runs and serialization.** Deletion is refused with `409` `conversation_run_active` while the conversation has an `admitted` or `streaming` run, a stale one included: deletion never recovers or settles runs (the existing D14 triggers do that), so a stale active run keeps `409` until recovery has settled it. Deletion and run admission of one owner are serialized by the existing owner advisory lock, taken first in both transactions (the established lock order: owner lock, then run, quota, attempt and budget rows). Inside the lock, deletion rechecks ownership, deletion state and active runs, and admission rechecks that the conversation is still the owner's and not deleted. Whichever commits first decides: a run admitted first makes deletion `409`; a deletion first makes admission `404` and leaves no run, message, quota or reservation.
- **M4 — Rename.** `PATCH /api/v1/conversations/{id}` takes `{"title"}`: trimmed, 1–100 characters, no control characters, unknown fields rejected; validation errors carry field locations only. Renaming is allowed while a run is active. A conversation without a title (all existing ones) keeps the default label "Conversation", shown by the client; the API returns `title: null`.
- **M5 — Schema and privileges.** Migration `d4a7c2e91b35` adds nullable `title` (`varchar(100)`, check `char_length BETWEEN 1 AND 100`) and `deleted_at`. The runtime role `aiel_app` gets `UPDATE (title, deleted_at)` only: still no `DELETE`, no `TRUNCATE` and no update of owner, creation time or identifiers. Downgrade drops the columns, which discards titles and deletion marks.
- **M6 — Client.** Each conversation has an accessible ellipsis menu (Rename, Delete) on the Radix UI already installed (`radix-ui`; no new dependency): a rename dialog and a deletion confirmation, with pending, validation, conflict and error states. After deletion the conversation's cached data is removed, the list is refreshed and, if it was selected, the address leaves it. The cache stays session-scoped (DI-121).

Code: `app/modules/conversations/api.py`, `runs.py` (`delete_conversation`, the admission recheck), `infrastructure/conversations.py`, `infrastructure/runs.py`, `infrastructure/models.py`; `apps/web/src/features/workspace/ConversationActions.tsx`. Tests: `tests/integration/test_conversation_management.py` (PostgreSQL concurrency of deletion and admission, privileges, retained records, authorization), `tests/integration/test_migrations.py`, `ConversationActions.test.tsx`, `e2e/workspace.spec.ts`.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| The gateway calls Identity to reserve and settle | Violates `process-layers` (infrastructure would depend on a domain module) and puts user-specific budget policy in infrastructure |
| A reserve-and-settle port implemented by Conversations and called by the gateway | Possible, but spreads the transaction boundaries into infrastructure. A grant checked by the gateway is narrower and keeps every database write in the use case |
| Reuse the quota counters for money | The counters only increment and cannot release or settle an amount |
| Restore expired reservations | Execution may have happened. Restoring funds would allow spending beyond the admission budget |
| Retry on every 429, 529 or 5xx | The providers do not document these as non-billable. A blind retry can double-bill, and each attempt would be charged at its full reservation |
| tiktoken for OpenAI admission estimates | No mapping for current models and a further HTTP stack (`requests`) with runtime downloads. The byte estimate is simpler and more conservative for both providers |
| Anthropic `count_tokens` before every request | An extra network call and failure mode per admission, without guaranteeing the cost bound |
| `GET` with `EventSource` | Cannot send `Authorization` headers or a request body |
| Event replay with a persisted event log | Not required. Status recovery gives the authoritative result at lower cost |
| A background worker for runs | The job platform arrives in Stage 4. Request-task execution with lazy recovery is proportionate |

## Rationale and trade-offs

- **Gains:**
  - The grant gives one place where model, parameters and money meet, without infrastructure knowing users.
  - State-conditional transitions give exactly-once terminal outcomes and settlements without distributed locks.
  - Conservative estimation and settlement keep the admission limits honest when provider evidence is missing.
- **Costs:**
  - **Overstated spend:** ambiguous failures are charged at their full reservation, so recorded spend can overstate real spend.
  - **Over-reservation:** the byte estimate over-reserves (roughly four times for English text), which reduces the number of concurrent long requests a budget admits.
  - **Fewer retries:** few automatic retries means more user-visible failures under provider load.
  - **Two HTTP stacks** in the API process.

## Consequences

- **Block 3.2:** registry and price sets with verification dates; startup validation; a capability check through the Models APIs once the developer has access (free calls, no generation).
- **Blocks 3.3–3.4:**
  - gateway and grant revalidation;
  - adapters with `max_retries=0`, `store: false` and no caching or tools;
  - normalized stop reasons, usage and errors;
  - tests with `httpx2` mock transports.
- **Block 3.5:** cost formulas, rounding and usage records.
- **Block 3.6:**
  - budget ledger migrations and grants;
  - concurrency, lock-order, idempotency, expiry and overrun tests;
  - the first bounded real calls, under provider spend limits.
- **Block 3.7:** policies and negative routing tests (T30, T31).
- **Block 3.8:**
  - conversations, runs, attempts, SSE, cancellation and recovery;
  - two-user isolation tests;
  - contract schemas.
- **Block 3.9:** Workspace chat, safe Markdown (T05) and the SSE client (own `fetch` and `ReadableStream` parser, no dependency).
- **Security status:** no Security control becomes `Verified` through this ADR. Controls are verified only by the tests and checks of the implementing blocks.

## Related documentation

[Architecture](../ARCHITECTURE.md) · [Security](../SECURITY.md) · [Tech Stack](../TECH_STACK.md) · [Implementation Roadmap](../IMPLEMENTATION_ROADMAP.md) · [Project Status](../PROJECT_STATUS.md)
