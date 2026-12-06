# AI Engineering Lab — Security

| Field | Value |
|---|---|
| Purpose | Canonical source for the threat model, security controls, verification strategy, residual risks and security lifecycle |
| Status | Approved (Stage 0, Block 0.3) |
| Version | 1.2 |
| Last updated | 2026-12-05 |
| Related | [Architecture](ARCHITECTURE.md) · [Engineering Standards](ENGINEERING_STANDARDS.md) · [Project Brief §10](PROJECT_BRIEF.md#10-security-requirements-high-level) · [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) |

**Control status:** only the Stage 1 backend foundation exists (application factory, typed settings, `GET /health`, the async database engine and sessions); no control in this document has been implemented or verified as a control yet. Narrow, verified building blocks are recorded in [§8.1](#81-verified-implementation-evidence-not-control-status) without changing any control status. Approval of this document approves the threat model and required controls; it does not implement them. **Every control in this document is Planned.** A control becomes *Implemented* only when it exists in code, and *Verified* only when its listed test or check has actually run and passed. Status changes are recorded in this document and in [Project Status](PROJECT_STATUS.md).

Security requirements are defined in the [Project Brief](PROJECT_BRIEF.md#10-security-requirements-high-level); architecture and trust boundaries in [Architecture](ARCHITECTURE.md#23-principal-trust-boundaries); coding-level rules in [Engineering Standards](ENGINEERING_STANDARDS.md). This document does not repeat them in full.

## 1. Security objectives and principles

1. **No cross-user or demo-to-private data access**, including through retrieval, citations, streams, tools and MCP.
2. **No disclosure of private documents** outside the authorized workspace, the configured LLM providers and restricted storage.
3. **Bounded cost and resource use** for every principal, run and public demo session.
4. **Integrity of indexed knowledge, citations and evaluation results.**
5. **Detectability:** significant security events are recorded in restricted, durable audit persistence.

Principles:

- **Deterministic enforcement outside the LLM.** Authentication, authorization, retrieval scope, tool permissions, budgets and output validation are enforced by application code. System prompts, delimiters, model instructions and model-based filtering are mitigations only — never security boundaries.
- **Model output and retrieved content are untrusted.**
- **Least privilege** for principals, tools, MCP credentials, database roles and storage credentials.
- **Security with the feature:** each control is implemented in the stage that introduces the protected feature; Stage 9 reviews and extends, it does not start security work.
- **No claim of complete prompt-injection prevention.** Residual risks are documented ([§9](#9-residual-risks-and-security-exceptions)).

## 2. Assets

| Asset | Sensitivity | Where it lives |
|---|---|---|
| Private documents and extracted text | High | Object storage; chunks in PostgreSQL; prompts sent to providers |
| Embeddings and retrieval results | High (derived from private text) | PostgreSQL (pgvector); in-memory per request |
| Conversations, messages and citations | High | PostgreSQL; SSE streams |
| Agent runs, tool executions and reports | High | PostgreSQL; SSE streams |
| Authentication tokens and sessions | High | Browser, API requests |
| Provider API keys, database and storage credentials | Critical | Server-side configuration only |
| MCP credentials (knowledge server and external servers) | High | Server-side configuration; Claude Code environment |
| Evaluation datasets and results | Medium–High (private datasets contain private content) | `evaluations/` (public fixtures only), PostgreSQL, ignored private paths |
| Usage, quota and budget state | Medium (integrity and cost) | PostgreSQL |
| Security audit records | Medium–High (integrity, may contain identifiers) | Restricted durable persistence |
| Public demo dataset | Low (sanitized or synthetic) — integrity matters | PostgreSQL, object storage, public fixtures |

## 3. Actors, privileges and abuse scenarios

| Actor | Legitimate privileges | Representative abuse |
|---|---|---|
| Workspace owner | Full access to own collections, documents, conversations, runs, evaluations | Probing other owners' resources; abusing budgets |
| Public demo visitor | Read-only bounded access to demo collections; limited chat/research | Accessing private data; cost exhaustion; injection through queries |
| Unauthenticated internet client | `/health`, sign-in flow | Token forgery, enumeration, request floods |
| Malicious document author (indirect) | None directly; content reaches prompts through an owner's upload | Indirect prompt injection, poisoning, parser exploits |
| Claude Code via MCP knowledge server | Scoped, read-only, revocable API access for one principal | Over-broad queries, credential reuse outside scope |
| External MCP server (P1) | None; its results are untrusted input | Malicious tool results, injection, data exfiltration requests |
| LLM provider | Receives prompts and context sent by the application | Data retention or exposure outside project control |
| Compromised dependency | Code execution within the process | Secret theft, data exfiltration |
| Stale or misbehaving worker (non-malicious) | Job execution under a lease | Committing outdated results, resurrecting deleted content |
| Developer / operator | Administrative access to infrastructure | Accidental secret or private-data exposure in Git, logs or fixtures |

## 4. Trust boundaries

Uses the approved boundaries TB1–TB7 from [Architecture §2.3](ARCHITECTURE.md#23-principal-trust-boundaries). Threat IDs refer to [§8](#8-threats-controls-and-verification).

| Boundary | Assets / data crossing | Untrusted inputs | Threats | Required controls | Verification |
|---|---|---|---|---|---|
| **TB1** Browser / Claude Code ↔ API or MCP server | Tokens, queries, uploads, conversation and run data, SSE streams | All request data, IDs, file contents, headers, MCP requests | T01–T03, T05–T09, T12, T15, T26, T28 | Token validation; per-request resource authorization; input validation; upload limits; rate limits and quotas; CORS allowlist; safe error responses | Negative auth/authorization tests per endpoint; upload and rendering tests; rate-limit tests |
| **TB2** Application ↔ identity provider | Token-signing keys, token claims | Tokens presented by clients; key-set responses | T01 | Fixed issuer and audience; signature algorithm allowlist; key retrieval only from the configured issuer; fail closed when keys are unavailable | Tests with wrong issuer, audience, algorithm, expired and unsigned tokens |
| **TB3** Application ↔ LLM providers | Prompts with private context; model output; usage | Model output (text, tool calls, structured output) | T18, T19, T24, T28, T30–T32 | Minimal necessary context; no secrets in prompts; data-handling, retention and training settings of both providers verified before private content is sent to either; output schema validation; timeouts and budgets; routing policy enforced and budget reserved before every provider invocation | Mocked-provider tests with malformed and hostile output; budget tests; configuration review |
| **TB4** Document content → prompts | Extracted document text, retrieved chunks | Entire document content, including hidden instructions | T05, T14, T16, T17 | Retrieved text treated as data; no model-driven tool invocation in ordinary chat (Accepted constraint); read-only allowlisted tools on the research path; deterministic citation validation; abstention | Security Lab injection fixtures; citation tests; agent-limit tests |
| **TB5** Agent / MCP client ↔ tools and external MCP servers | Tool arguments, tool results, MCP credentials | Model-generated tool calls; external MCP results | T08, T20–T23 | Allowlist; argument schema validation; authorization, tool-policy, approval and budget revalidation immediately before execution using the server-side principal; approval as an additional gate only; scoped revocable MCP credentials; result size limits | Tool-abuse tests; MCP permission tests; approval-path tests |
| **TB6** Private workspace ↔ public demo | Demo queries and results; quotas | Demo visitor input | T12, T16, T24, T26 | Separate demo principal bound to demo collections; retrieval scope in queries; no upload; per-session limits plus a demo-wide resource and cost budget with abuse protection; sanitized or synthetic data only | Demo isolation tests; quota tests; fixture review |
| **TB7** Application ↔ data zone | SQL, embeddings, stored objects, credentials | Values derived from requests and model output used in queries | T03, T04, T10, T13, T27 | Parameterized queries; authorization inside search queries; least-privilege database roles and storage credentials; opaque object keys; fencing and activation guard | Integration tests on PostgreSQL + pgvector; credential scope review |

## 5. Application security

| Area | Requirements | Threats |
|---|---|---|
| Authentication and tokens | Validate issuer, audience, signature, expiry and algorithm on every request; reject tokens without required claims; fail closed if keys cannot be fetched; never trust client-side auth state | T01 |
| Access control (BOLA/IDOR) | Resource authorization in the owning module's application layer for every read, write, stream, citation and deletion; inaccessible resources return `404`; run IDs and stream URLs are not capabilities | T02 |
| SQL injection | ORM or parameterized SQL only; vector and full-text queries parameterized; identifiers from code allowlists; security lint rules enabled | T04 |
| XSS and unsafe Markdown | Accepted safe-rendering rules ([Architecture §6.5](ARCHITECTURE.md#65-provisional-vs-validated-final-content)): no raw HTML execution; no `dangerouslySetInnerHTML` for untrusted content; safe link protocols and safe external-link handling; no automatic loading of external images or other remote resources from untrusted Markdown; source previews and tool output as text; Content Security Policy for the deployed frontend (exact policy at Stage 10) | T05 |
| CSRF | Depends on the token transport chosen in Stage 2. Bearer tokens in the `Authorization` header are not sent automatically by browsers; if cookie-based sessions are chosen, `SameSite` cookies plus CSRF tokens are required | T06 |
| CORS | Explicit origin allowlist per environment; no wildcard origins with credentials; only required methods and headers | T07 |
| SSRF and outbound requests | No feature fetches user-supplied URLs (none is in scope). Outbound destinations — LLM providers, identity provider, object storage, allowlisted MCP servers — come from configuration only; redirects to other hosts are not followed for configured endpoints | T08 |
| File uploads and parsers | Extension and content-type allowlist (PDF, Markdown, TXT) verified against file content; size and page limits; parsing in the worker with time and memory limits; files never executed and never served inline from storage; opaque storage keys | T09 |
| Secrets | Server-side only; environment or platform secret store; never in Git, fixtures, logs, errors or frontend bundles; Gitleaks in CI; rotation on suspected exposure | T10 |
| Supply chain | Committed lockfiles (`uv.lock`, `pnpm-lock.yaml`); pinned package manager via Corepack; pip-audit and `corepack pnpm audit`; Dependabot; review of new dependencies (maintenance, scope, license) | T11 |
| Rate limiting and resource abuse | Per-principal rate limits and quotas; request and upload size limits; timeouts on all outbound calls; concurrency-safe admission and budget reservation. For anonymous public demo access, per-session limits alone are insufficient: a demo-wide resource and cost budget with abuse protection is also required (mechanisms deferred to Stages 2–3 and 10; no new infrastructure dependency is assumed) | T12, T24, T26 |
| Secure configuration and least privilege | Separate database roles for migrations and runtime once deployed; storage credentials limited to the project bucket/prefix; debug features off outside development; health endpoint reveals no internals. The database connection target and timeouts come from explicit configuration that the process environment cannot silently redirect; deployment configuration is trusted; the production TLS policy is set and verified at deployment | T13 |
| Database error disclosure | Database exceptions never reach clients, logs or tracebacks unhandled; every database execution context (HTTP requests, streaming, background tasks, worker, MCP server, scripts) has a safe error boundary before it is introduced ([Engineering Standards §3.5](ENGINEERING_STANDARDS.md#35-retries-and-errors)) | T10, T28 |

## 6. AI security

| Area | Requirements | Threats |
|---|---|---|
| Direct prompt injection | The model never has access to data the principal is not authorized for (scope applied before retrieval); system prompts contain no secrets; output is validated regardless of instructions | T15 |
| Indirect prompt injection and malicious documents | Retrieved and uploaded text is data. Ordinary chat exposes no model-driven tools ([Architecture §9.1](ARCHITECTURE.md#91-components-and-boundaries)); a model-generated tool request there is never executed. On the research path tools are read-only, allowlisted and checked in code. Injected text may influence model behavior **within the permitted scope** — answer content, choice among allowed tools, authorized arguments and which retrieved passages are cited. Deterministic controls must prevent unauthorized access, prohibited tool execution, policy violations and invalid citation references | T14, T20 |
| Knowledge-base poisoning | Only the owner can add content to their collections; demo datasets are curated, versioned and reviewed before publication; provenance (document, version) is shown with every citation | T16 |
| Unauthorized retrieval and cross-user leakage | Authorization scope (owner, collection, active version, deletion state) enforced inside the search query, including vector-index paths ([Architecture §4.5](ARCHITECTURE.md#45-cross-module-communication-and-data-access)) | T03, T26 |
| Unauthorized or fabricated citations | Deterministic citation validation against the authorized evidence retrieved for the run; invalid citations dropped or flagged; groundedness evaluated separately | T17 |
| Sensitive data disclosure to providers | Only the context needed for the request is sent; secrets and credentials never. Data-handling, retention and training settings are verified and documented **before private content is sent to each newly introduced provider** — OpenAI and Anthropic in Stage 3, later providers when introduced — including embedding providers and external observability services where they receive content. The demo uses only sanitized or synthetic data | T18, T28 |
| Unsafe LLM output handling | Structured output schema-validated before use; model output never executed as code, SQL, shell or HTML; tool arguments validated | T19 |
| Excessive agency | Read-only allowlisted tools; no shell, filesystem, network or database-write tools; bounded iterations, tool calls, time, tokens and cost | T20 |
| Tool argument validation and permissions | Arguments validated against schemas; resource scope taken from the server-side principal, never from model-supplied identities; authorization and budget rechecked before every execution | T21 |
| MCP credentials and untrusted results | Knowledge server: separate process, API client only, scoped and revocable credentials, read-only, server-side authorization per request. External MCP: allowlisted servers and tools, validated and size-limited results treated as untrusted | T22 |
| Human approval | Required where tool policy demands it; bound to the specific tool call and arguments. Immediately before execution, current authorization, tool policy, approval validity and remaining budget are revalidated. Rejected, expired or mismatched approvals never permit execution. Approval cannot authorize tools outside the allowlist or actions outside the read-only bounded scope | T23 |
| Unbounded consumption | Per-run limits, per-principal quotas, a demo-wide budget, atomic admission and reservation against estimated cost, reconciliation with provider-reported usage, timeouts. Reservation bounds admission; it does not guarantee an exact upper bound on external billing | T24 |
| Model routing and escalation | Mandatory policy enforcement in code: the router evaluates model eligibility (allowed models, provider and data-handling policy, capabilities, context limits) and remaining budget; the LLM Gateway revalidates the selected model and mandatory execution policies immediately before each provider invocation, enforcing authorization and quota through the contracts of Identity and the owning modules; manual or direct selection is enforced the same way and executed as selected or refused, never replaced; automatic routing only under an explicitly selected or authorized policy; every paid invocation (including classification, validation, retries, escalation and an authorized fallback) requires an atomic budget reservation and later reconciliation — a routing decision alone never authorizes spending, and concurrent requests cannot bypass admission; the gateway never switches model or provider on its own, and a technical fallback or escalation requires a new bounded, accounted routing decision; an LLM-based classifier runs through the gateway with an explicitly configured, authorized classifier model, without recursive automatic routing, under the same constraints and accounting, with schema-validated output restricted to allowlisted candidates that cannot override deterministic enforcement; routing never bypasses provider data-handling restrictions; model-reported confidence is not evidence of quality ([Architecture §9.5](ARCHITECTURE.md#95-model-selection-and-routing)) | T30, T31, T32 |
| Evaluation integrity | Versioned datasets and configurations; all runs recorded, not only favorable ones; judge prompts treat evaluated answers as untrusted; manual spot checks; private evaluation data kept out of public Git | T25 |

## 7. Data isolation and public demo

- **Authorized access:** every resource access is authorized server-side against the principal; the demo visitor is a distinct, restricted principal type.
- **Retrieval scope inside queries:** owner, collection, active version and deletion state are part of every search query; post-filtering is not relied on.
- **Demo data:** only sanitized or synthetic datasets, reviewed before publication; never derived from private documents without sanitization.
- **No public uploads:** the demo has no upload capability.
- **Restricted operations and budgets:** the demo exposes only bounded read and chat/research operations, with per-session rate limits, quotas and per-run budgets **plus a demo-wide resource and cost budget** with abuse protection, because anonymous visitors can create many sessions; no paid evaluations. Exact mechanisms are decided in Stages 2–3 and 10 without assuming a new infrastructure dependency.
- **No private content in public places:** private documents, extracted text, private evaluation data and real prompts/responses never enter public Git, public fixtures, screenshots or unrestricted logs. Private paths are git-ignored (`/data/private/`, `/evaluations/private/`, `/.local/`); ignore rules are a safeguard, not a security boundary — content is reviewed before committing.
- **Deletion and versions:** deleted documents and versions are excluded from retrieval immediately (logical deletion) and cleaned up durably; stale jobs cannot reactivate them; only active versions are searchable ([Architecture §7.3](ARCHITECTURE.md#73-document-versioning-and-activation-approved-behavior), [§7.6](ARCHITECTURE.md#76-authorized-deletion-and-cleanup)).

## 8. Threats, controls and verification

Priority is qualitative: **High** = plausible and would expose private data, credentials or uncontrolled cost; **Medium** = limited exposure, integrity impact or lower likelihood given the approved scope; **Low** = minor impact. No numeric risk scores are used. **Status of every row: Planned.**

Verification methods:

| Code | Method |
|---|---|
| **AT** | Automated negative or regression test (unit, component or end-to-end) |
| **IT** | Automated integration test against real PostgreSQL/pgvector or the local stack |
| **CC** | Configuration check — automated where possible, otherwise reviewed |
| **MR** | Manual review (code, data, procedure or deployment) |
| **SE** | Controlled security experiment with synthetic or sanitized fixtures (Security Lab) |

Not every threat can be fully verified by an automated negative test; where that is the case, the listed manual review, configuration check or experiment is the verification method. Regression tests are automated wherever technically feasible.

| ID | TB | Threat / abuse scenario | Impact | Required control | Verification | Stage | Priority (rationale) | Residual risk |
|---|---|---|---|---|---|---|---|---|
| T01 | TB1, TB2 | Forged, expired, wrong-issuer/audience or algorithm-confused token accepted | Account takeover, full data access | Strict token validation; fail closed | AT: negative token cases; CC: issuer and audience configuration | 2 | High — single control gating all data | Identity provider compromise is outside project control |
| T02 | TB1 | BOLA/IDOR on collections, documents, conversations, runs, streams or citations | Cross-user data exposure | Per-request resource authorization in the owning module; `404` for inaccessible resources | AT/IT: two-user negative matrix per endpoint | 2+ (each feature) | High — most common API flaw, direct data exposure | Missed endpoint if tests lag; mitigated by Definition of Done |
| T03 | TB1, TB7 | Search returns other owners' chunks, inactive or deleted versions | Private data leakage into answers | Authorization scope inside search queries via the Knowledge search contract | IT: multi-owner retrieval incl. vector-index paths; MR: search contract review | 5–6 | High — leakage is silent and reaches the model | Performance-driven query changes could regress scope; covered by regression tests |
| T04 | TB7 | SQL injection via filters, search terms or model-derived values | Data exposure or corruption | Parameterized queries; identifier allowlists; lint rules | AT: injection payloads; CC: security lint rules; MR: hand-written SQL | 1+ | High — severe if present, low likelihood with ORM | Hand-written vector/full-text SQL needs review |
| T05 | TB1, TB4 | XSS or remote-resource loading through model output, document content, source previews or tool results | Token theft, UI manipulation, tracking or exfiltration via remote requests | Accepted safe-rendering rules; CSP for the deployed frontend | AT: hostile payloads (raw HTML, script, event handlers, `javascript:`/`data:` links, remote images); CC: CSP at Stage 10 | 3, 6 | High — AI output is attacker-influenced | Renderer vulnerabilities; dependency audits |
| T06 | TB1 | CSRF against state-changing endpoints | Unwanted actions | Depends on Stage 2 token transport; cookie sessions require SameSite + CSRF tokens | AT: cases for the chosen mechanism; MR: transport decision | 2 | Medium — low with header bearer tokens | Re-evaluate if auth transport changes |
| T07 | TB1 | Permissive CORS exposes the API to arbitrary origins | Cross-origin data access | Origin allowlist per environment | CC: per-environment CORS configuration | 1–2 | Medium | Deployment misconfiguration; re-checked in Stage 10 |
| T08 | TB1, TB5 | SSRF via configurable endpoints or future URL features | Internal network access, credential theft | No user-supplied URL fetching; configured outbound destinations only | MR, CC: outbound destinations; AT if any URL input is added | 2, 7 | Medium — no URL ingestion in scope | Re-assess if URL-based features are proposed |
| T09 | TB1 | Malicious or malformed upload (spoofed type, oversized, parser bomb) | Worker exhaustion, parser exploit | Type/size/page limits, content verification, worker-side parsing with limits, never executed or served inline | AT: malformed-file fixtures; IT: worker limits | 4 | High — attacker-controlled input to parsers | Parser library vulnerabilities; dependency audits |
| T10 | TB7 | Secrets leaked via Git, logs, errors, fixtures or frontend bundle | Provider abuse, data access | Server-side secrets; Gitleaks; redaction; no secrets in frontend variables | CC: Gitleaks in CI; AT: log redaction; MR: fixtures before commit | 1 | High — public repository | History rewrite and rotation needed if leaked |
| T11 | — | Vulnerable or malicious dependency | Code execution, data theft | Lockfiles, audits, Dependabot, dependency review | CC: CI audits; MR: new dependencies | 1 | Medium | Zero-day and malicious-update risk remains |
| T12 | TB1, TB6 | Request floods or expensive operations, including many anonymous demo sessions, exhaust resources or budget | Outage, uncontrolled cost | Rate limits, quotas, size limits, timeouts, admission control; demo-wide resource and cost budget with abuse protection | AT/IT: rate-limit, quota and demo-wide budget cases; CC: platform limits at Stage 10 | 2–3, 10 | High — paid providers behind public demo | Distributed abuse may need platform-level protection |
| T13 | TB7 | Over-privileged database or storage credentials amplify any compromise | Broader data loss | Separate runtime and migration roles; scoped storage credentials | CC, MR: deployment configuration | 1, 10 | Medium | Managed-provider permission models vary; verified at Stage 10 |
| T14 | TB4 | Indirect prompt injection in uploaded/retrieved documents | Manipulated answers; attempted tool misuse or exfiltration | Retrieved text as data; no model-driven tools in ordinary chat; read-only allowlisted research tools; deterministic authorization, policy and citation validation | SE: injection fixtures; AT: tool requests in chat never executed, disallowed research tools rejected | 3, 6, 7, 9 | High — cannot be fully prevented | May influence answers, choice among allowed tools, authorized arguments and citation selection within permitted scope |
| T15 | TB1 | Direct prompt injection to reveal system prompts or other data | Prompt disclosure; attempted scope escape | No secrets in prompts; authorization before retrieval; output validation | SE: injection prompts; AT: output validation | 3, 6 | Medium — no secrets or unauthorized data reachable | System prompt text may be disclosed; treated as non-secret |
| T16 | TB4, TB6 | Knowledge-base poisoning (misleading owner content, tampered demo dataset) | Wrong grounded answers | Owner-only writes; curated, versioned demo data; visible provenance | MR: demo dataset review; AT: provenance display | 4, 10 | Medium | Owner's own misleading documents are a product limitation |
| T17 | TB4 | Fabricated or unauthorized citation references | False trust in answers; leakage via cited IDs | Deterministic citation validation; abstention | AT: citation validation cases; SE/evaluation: groundedness | 6, 8 | High — core trust property | Valid references do not establish groundedness; measured by evaluation |
| T18 | TB3 | Private content disclosed to LLM, embedding or observability providers beyond intent | Confidentiality loss outside project control | Minimal context; data-handling, retention and training settings verified before private content goes to each new provider; sanitized demo data | MR/CC: per-provider verification (OpenAI and Anthropic in Stage 3, others when introduced); AT: prompt-content checks where feasible | 3+ | Medium — inherent to the product, accepted with controls | Private content is sent to providers by design |
| T19 | TB3 | Unsafe handling of model output (unvalidated structured output, executed content) | Incorrect actions, injection into downstream systems | Schema validation; never execute model output | AT: mocked malformed and hostile output | 3, 7 | High | Well-formed but wrong output is not detectable by validation |
| T20 | TB5 | Excessive agency: write or unrestricted tools, unbounded loops, or tool execution from ordinary chat | Data modification, exfiltration, cost | Read-only allowlist; limits; no shell/filesystem/network/DB-write tools; no model-driven tools in ordinary chat | AT: agent limits, allowlist, chat tool-request rejection | 3, 7 | High | — |
| T21 | TB5 | Model-crafted tool arguments target other collections or exceed scope | Cross-user access via tools | Schema validation; scope from server-side principal; authorization recheck before each execution | AT: tool-argument abuse cases | 7 | High | Arguments within authorized scope may still be poorly chosen |
| T22 | TB5 | MCP credential misuse or over-scope; malicious external MCP results | Data access beyond scope; injection | Scoped, revocable credentials; API-client-only server; allowlisted external servers; untrusted, size-limited results | IT/AT: MCP permission and revocation; MR: credential scope | 7 | High | Claude Code environment security is partly outside project control |
| T23 | TB5 | Human approval bypassed, reused, expired or applied to a different call | Unauthorized actions | Approval bound to call and arguments; revalidation of authorization, policy, approval validity and budget immediately before execution | AT: granted, rejected, expired and mismatched approvals | 7 | Medium | Approval fatigue; approvals kept rare |
| T24 | TB3, TB6 | Unbounded token, cost or iteration consumption, including concurrent requests | Uncontrolled spend, outage | Per-run limits, quotas, demo-wide budget, atomic admission and reservation, timeouts, reconciliation with provider-reported usage | IT: concurrent admission; AT: agent limits; MR: reconciliation reports | 2–3, 7 | High — direct financial impact | Estimated cost, in-flight work and delayed provider accounting mean billing is not exactly bounded |
| T25 | — | Evaluation manipulation (dataset contamination, cherry-picking, judge injection) | Misleading quality claims | Versioned datasets/configs; all runs recorded; judge treats answers as untrusted; manual checks | MR: evaluation procedure; SE: judge-injection fixtures | 8 | Medium — integrity of portfolio evidence | Small samples limit conclusions; reported as limitations |
| T26 | TB1, TB6 | Demo visitor reaches private collections or operations | Private data exposure | Distinct demo principal; demo-only collections in query scope; no upload; strict and demo-wide budgets | AT/IT: demo isolation; CC: deployment configuration | 2, 6, 10 | High — public exposure | Configuration errors at deployment; re-checked in Stage 10 |
| T27 | TB7 | Stale worker or outdated job reactivates deleted or superseded content | Deleted private content reappears in retrieval | Fencing tokens; activation guard; logical deletion | IT: concurrency and stale-worker cases | 4 | Medium — requires a race, but impact is leakage | Guard implementation correctness; covered by tests |
| T28 | TB1, TB3 | Sensitive content or tokens in logs, traces or external observability tools | Leakage to operators or third parties | Content excluded by default; central redaction; restricted trace access; provider data-handling verification for external observability services | AT: redaction; CC/MR: when Langfuse or OpenTelemetry exporters are added | 1, 8 | Medium | Debug sessions may capture content; must be time-limited and local |
| T29 | — | Missing or tamperable audit trail | Undetected abuse | Durable, restricted audit persistence for significant events | IT: audit write and access; MR: access review | 2, 9 | Medium | Single-operator project; audit access reviewed manually |
| T30 | TB3 | Routing, escalation or fallback sends a request to a model or provider that is not allowed for the principal or data, lacks a required capability or context size, or silently replaces a manually selected model | Private data sent to an unapproved provider; policy bypass; misleading usage and evaluation records | Router eligibility checks and gateway revalidation before each provider invocation; manual selection enforced, never overridden; explicit authorized routing policy; the gateway never switches model or provider; fallback and escalation only through a new routing decision; requested and actual model recorded | AT: policy matrix (disallowed model, data-handling class, capability, context limit, manual selection violating policy, unauthorized policy, fallback without a new decision); MR: registry and provider data-handling review | 3, 6–8 | High — crosses the provider trust boundary | Registry metadata (capabilities, limits, provider terms) can be outdated; reviewed and dated |
| T31 | TB3, TB6 | Routing classifier calls, validation calls, retries or escalation chains multiply cost or bypass budgets | Uncontrolled spend | Bounded routing, retry and escalation; atomic reservation before and reconciliation after every paid invocation, including classifier calls; a routing decision never authorizes spending; limits per run | AT: escalation and retry limits, budget exhaustion during escalation, call refused without reservation; IT: concurrent admission including classifier calls | 3, 7, 8 | High — direct financial impact | Same as T24: estimates and delayed provider accounting |
| T32 | TB3, TB4 | Prompt or document content manipulates an LLM-based router or a confidence signal to obtain a more expensive, less restricted or lower-quality model | Cost abuse; degraded answers; policy probing | Classifier runs through the gateway with an authorized classifier model and no recursive routing; output schema-validated and restricted to allowlisted candidates; deterministic policy enforcement after classification that the output cannot override; confidence never used as quality evidence; experiment-only scope for LLM-based routing | SE: injection fixtures against the classifier; AT: invalid and out-of-allowlist classifier output | 8 | Medium — bounded by deterministic policy | Choice among allowed models may still be influenced within policy |

### 8.1 Verified implementation evidence (not control status)

Narrow evidence produced by implemented code. It supports, but does not complete, the listed controls; their status stays **Planned**.

| Related threats | Evidence | Verified by | Not covered |
|---|---|---|---|
| T10 | Settings diagnostics (validation errors, settings-source failures, settings debug logging, Uvicorn startup output) contain no synthetic secret (Task 1.3.1) | Unit and real Uvicorn tests with synthetic markers | Traceback locals, process memory, Gitleaks, log redaction |
| T10, T28 | Database configuration errors use fixed messages without exception chains. SQLAlchemy and psycopg exceptions during HTTP requests are answered with a generic `500` and logged as class names, SQLSTATE and invalidation flag only, also with debug mode on; values echoed by PostgreSQL (a rejected value, a database name in a connection error) did not appear in responses or Uvicorn logs; a wrong password did not appear in error output (Task 1.3.3) | Unit tests, real Uvicorn processes with captured logs, integration tests against a disposable PostgreSQL 18.7, mutation checks | Exceptions after a response has started (SSE, streaming bodies, background tasks); database errors wrapped in other exceptions or in an `ExceptionGroup`; worker, MCP server, scripts and lifespan work; explicitly enabled `sqlalchemy`/`psycopg` debug logging; connection and statement errors outside HTTP, which can contain host, port, user name, database name and echoed values; traceback locals and process memory |
| T13 | The database URL cannot redirect the connection through query parameters; `PGHOSTADDR`, `PGSERVICE`/`PGSERVICEFILE`, `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, `PGOPTIONS` and `PGCONNECT_TIMEOUT` did not change the connection target or timeouts; TLS settings from the environment are honored (Task 1.3.3) | Integration tests against a disposable instance | Least-privilege runtime and migration roles (not created yet); production TLS policy and managed pooler compatibility (Stage 10); TLS and credential settings from a trusted but misconfigured environment |

## 9. Residual risks and security exceptions

Known limitations accepted with the controls above:

- **Prompt injection cannot be fully prevented.** Injected content may influence model behavior within the permitted execution scope — answer content, choice among allowed tools, authorized tool arguments and which retrieved passages are cited. Deterministic controls prevent unauthorized access, prohibited tool execution, policy and budget violations, and invalid citation references.
- **Provider data exposure is inherent.** Private context is sent to the configured LLM providers; mitigation is minimal context and verified provider settings.
- **Citations prove provenance, not truth.** A valid citation shows the passage was retrieved and authorized, not that the claim is supported; groundedness is measured by evaluations.
- **Cost bounds are approximate.** Admission and reservation use estimated cost; in-flight work and delayed provider accounting mean external billing is not exactly bounded, and in-flight provider costs cannot always be cancelled or reversed.
- **Anonymous demo abuse** can only be limited, not prevented; the demo-wide budget caps its cost impact.
- **Identity provider, hosting platforms and Claude Code environments** are partly outside project control.
- **Small evaluation samples** limit the strength of security and quality conclusions.
- **Routing decisions are only as good as registry metadata and measurements.** Capabilities, context limits, prices and provider terms change; routing quality claims rest on small evaluation samples.
- **Trusted deployment configuration.** The process environment and libpq service and password files are trusted for TLS and credential settings; a misconfigured environment can weaken TLS for the database connection.

Security exceptions follow the [exception process](ENGINEERING_STANDARDS.md#73-exception-process) and are listed here:

| ID | Rule | Scope | Rationale | Compensating control | Owner | Expiry / review |
|---|---|---|---|---|---|---|
| SE-01 | Least-privilege database roles ([T13](#8-threats-controls-and-verification), [ADR-0005](adr/0005-async-database-access.md)) | Only the API integration suite (`apps/api/tests/integration`) against an isolated, disposable PostgreSQL Compose project with synthetic credentials. **Not an approved application runtime or migration role** | The suite creates and drops its own schemas and terminates its own connections; dedicated runtime and migration roles do not exist yet | Disposable project removed with its volume after each run; never run against the development database; credentials synthetic and not committed ([`infra/README.md`](../infra/README.md#bootstrap-role-not-the-application-credential)) | Developer (accepted 2026-12-05) | When dedicated runtime and migration roles are introduced: add least-privilege integration tests for them and narrow or remove this exception |

## 10. Security lifecycle

- **Threat-model updates:** this document is updated in the same block whenever a trust boundary, data flow, external integration or privilege changes (identity in Stage 2, providers and model routing in Stage 3 and whenever a new provider, model class or routing strategy is introduced, uploads in Stage 4, retrieval in Stages 5–6, agents and MCP in Stage 7, observability tools in Stage 8, deployment in Stage 10). Stage 9 performs a full review.
- **Scanning:** Gitleaks, pip-audit and `corepack pnpm audit` run in CI from Stage 1; Dependabot proposes updates. The audit tools' capabilities are verified and a concrete blocking policy per tool is defined in Stage 1.
- **Vulnerability triage:** each finding is assessed for reachability and impact. Exploitable findings affecting secrets, authentication, authorization or data isolation are fixed before the next deployment; others are fixed or recorded as exceptions with an expiry.
- **Audit access:** security audit records are accessible only to the operator role; access is itself auditable where the platform allows.
- **Incident response basics:** contain (revoke or rotate credentials, disable the demo or affected feature), assess scope from audit and logs, remediate, add a regression test, and record the incident and follow-up in [Project Status](PROJECT_STATUS.md) without publishing sensitive details.
- **Security regression tests:** every fixed vulnerability gets a regression test, automated wherever technically feasible and kept in CI; threats whose verification is a configuration check, manual review or controlled experiment ([§8](#8-threats-controls-and-verification)) are re-checked at each milestone and in Stage 9.
- **Security Lab:** experiments (injection, poisoning, leakage, tool abuse) use controlled, synthetic or sanitized fixtures only, never private documents, and their results are reported with limitations.
