# AI Engineering Lab — UI Design Specification

| Field | Value |
|---|---|
| Purpose | Canonical visual direction, application shell, navigation and screen composition for the web application |
| Status | **Approved / Accepted** — visual direction approved by the developer and project architect, review questions resolved, final architectural acceptance (all 2026-12-07) |
| Version | 1.1 |
| Last updated | 2026-12-17 |
| Supersedes | Private design handoff v1.0 (2026-12-07), incorporated here with the approved architectural clarifications |
| Related | [Project Brief §4](PROJECT_BRIEF.md#4-core-product-capabilities) · [Architecture §5](ARCHITECTURE.md#5-frontend-architecture) · [Tech Stack §2](TECH_STACK.md#2-frontend) · [Engineering Standards §2](ENGINEERING_STANDARDS.md#2-frontend-standards) · [Security](SECURITY.md) · [ADR-0006](adr/0006-model-registry-and-routing.md) · [Project Status](PROJECT_STATUS.md) |

## 1. Authority and labels

This document defines **how** the application looks and is composed. It does not add, remove or reprioritize functionality. The [Project Brief](PROJECT_BRIEF.md), [Architecture](ARCHITECTURE.md), [Security](SECURITY.md), [Engineering Standards](ENGINEERING_STANDARDS.md), the [Implementation Roadmap](IMPLEMENTATION_ROADMAP.md) and the ADRs remain authoritative for functionality, architecture, security, priorities and scope. If this document conflicts with them, they win and the conflict is reported.

Every element is labeled with one of the following:

| Label | Meaning |
|---|---|
| **VD** — approved visual direction | Look, layout and composition approved for implementation |
| **AF** — approved functionality | Capability already approved in the canonical documents; this document only defines how it is shown |
| **PL** — planned implementation | When it is built (roadmap stage); nothing is implemented by this document |
| **IL** — illustrative | Sample content in the reference images (names, numbers, models, documents, results); never shipped as data |
| **UN** — unsupported | Shown in the reference images but not approved; must not be built or implied |

Implementation status (2026-12-08, Block 1.4 completed): the design tokens and typography (§3), the application shell and primary navigation with three visibly unavailable destinations (§4), the honest Workspace empty state, and the shell's loading and error states are implemented (Task 1.4.3, measured as [TB-004](benchmarks/results/TB-004-R001.md)). Section content (Workspace conversation, Documents & Collections, Agent Research, Evaluations) is not implemented. Since Task 2.4.2 (completed 2026-12-10) the header ends with the account control (§4: "Sign out" when signed in, no profile data; since Task 2.4.4 no header action while signed out, so the Workspace prompt holds the only sign-in action), and the Workspace shows a sign-in prompt, a session check or an error state until a session exists ([Architecture §6.2](ARCHITECTURE.md#62-authentication-and-authorization-boundaries)); no design change.

## 2. Visual references

Four high-fidelity reference images (1 Workspace, 2 Documents & Collections, 3 Agent Research, 4 Evaluations & Security Lab) and the original v1.0 handoff were reviewed and approved as **visual direction only**. They are not pixel-perfect contracts and not evidence of implemented features.

- They are **private** and are not part of the repository: they contain personal names and private project examples. Authorized local developers find them in the git-ignored `.local/design/` directory of their checkout (files `01-workspace.png`, `02-documents-collections.png`, `03-agent-research.png`, `04-evaluations-security.png` and `UI_DESIGN_SPECIFICATION.md`). They are not linked from public documentation.
- This document is self-contained: implementation must be possible without them.
- Public screenshots or redacted references require a separate, explicit decision.

## 3. Design system (VD)

**Character:** premium, dark-first AI knowledge and research SaaS for engineers. Dark navy surfaces with restrained indigo/violet accents; thin borders, minimal shadows and motion; no decorative gradients except subtle accents; no excessive cards or density. Light theme: not planned.

### 3.1 Color tokens

Semantic tokens are defined as CSS variables and mapped to Tailwind CSS and shadcn/ui theme names. Components use tokens, never raw hex values. There are two groups:

- the approved **brand palette**, used for surfaces, decoration, status and non-text indicators;
- the approved **functional accessibility tokens**, used wherever text legibility or the identification of a control depends on contrast.

| Token | Value | Use |
|---|---|---|
| `--background` | `#090E19` | Application background |
| `--sidebar` | `#0E1422` | Sidebar |
| `--surface` | `#131B2B` | Cards, panels |
| `--surface-elevated` | `#1A2335` | Popovers, menus, raised panels |
| `--border` | `#263145` | Decorative dividers and card outlines |
| `--primary` | `#6366F1` | Brand indigo: active indicators, icons, large text, charts |
| `--accent` | `#8B5CF6` | Violet accent: highlights, secondary chart series |
| `--foreground` | `#F1F5F9` | Body text |
| `--muted-foreground` | `#94A3B8` | Secondary text, labels |
| `--success` | `#34D399` | Success status |
| `--warning` | `#FBBF24` | Warning status |
| `--destructive` | `#F87171` | Error and destructive status |

**Contrast verification (WCAG 2.x formula, computed 2026-12-07):**

| Foreground | On background / sidebar / surface / elevated | Result |
|---|---|---|
| `--foreground` | 17.6 / 16.8 / 15.7 / 14.4 | Normal text everywhere |
| `--muted-foreground` | 7.5 / 7.2 / 6.7 / 6.1 | Normal text everywhere |
| `--success`, `--warning`, `--destructive` | ≥ 5.7 on every surface | Normal text everywhere |
| `--primary` `#6366F1` | 4.3 / 4.1 / 3.9 / 3.5 | **Below 4.5:1** — not for normal-size text; meets 3:1 for large text and non-text indicators |
| `--accent` `#8B5CF6` | 4.6 / 4.3 / 4.1 / 3.7 | Below 4.5:1 except on `--background` |
| `--foreground` on a `--primary` fill | 4.1 (white: 4.5) | **Below 4.5:1** for button labels |
| `--border` | 1.5 / 1.4 / 1.3 / 1.2 | Decorative only; not sufficient where a boundary identifies a control |

**Functional accessibility tokens** (approved 2026-12-07; added to, not replacing, the brand palette):

| Token | Value | Contrast | Use |
|---|---|---|---|
| `--primary-strong` | `#4F46E5` | label `#F1F5F9` 5.7:1, white 6.3:1 | Filled primary buttons |
| `--primary-text` / `--ring` | `#818CF8` | ≥ 5.3:1 on every surface | Links, primary-hue text, focus indicator |
| `--accent-text` | `#A78BFA` | ≥ 5.8:1 on every surface | Accent-hue text |
| `--input` / `--border-strong` | `#64748B` | ≥ 3.3:1 on every surface | Functional input and control boundaries |

Rules:

- Normal-size text in the primary or accent hue uses `--primary-text` or `--accent-text`, never `--primary` or `--accent`.
- Filled primary buttons use `--primary-strong`.
- Boundaries that identify a control use `--input`; `--border` stays decorative.

The ratios above are calculated for the palette only. Actual foreground/background combinations, overlays, opacity and interactive states (hover, active, disabled, focus) are verified during implementation. The palette calculation alone establishes no WCAG compliance.

### 3.2 Typography, spacing and iconography

- **Fonts:** Inter for UI text; JetBrains Mono for identifiers, model names, token counts, timings, costs and code.
  - Delivery (approved 2026-12-07): locally bundled variable fonts from Fontsource, `@fontsource-variable/inter` and `@fontsource-variable/jetbrains-mono`, served with the application and never from a third-party font CDN.
  - System font stacks are the fallback.
  - Package compatibility and licensing are verified when the UI foundation is implemented. Nothing is installed yet.
- **Spacing and shape:** 4 px spacing base; 8–12 px radius for cards and controls; 16–24 px content gutters.
- **Icons:** Lucide only, with accessible labels for icon-only controls.
- **Charts:** Recharts (Stage 8), using token colors and always with a text or table alternative.
- **Components:** shadcn/ui on Radix primitives; no additional UI framework.

## 4. Application shell and navigation (VD)

- One shared **`AppShell`** wraps every primary route. It composes **`AppHeader`** and **`AppSidebar`**, and renders route content through React Router's `<Outlet />`. It replaces the bare root layout of Task 1.4.2 and lives in the `app` layer ([Architecture §5](ARCHITECTURE.md#5-frontend-architecture)).
- **One** logo and wordmark ("AI Engineering Lab") in the sidebar or header.
- Each primary section has its own internal layout inside the shell (columns, tabs, contextual panels).
- **Sidebar:** collapsible to icons on desktop; a drawer on narrow screens. **Contextual panels**, such as the Workspace inspector, are collapsible, and below desktop width they become drawers or stack under the main content.
- **Header:** wordmark or breadcrumb and section actions supported by implemented features. Account controls appear only once Identity exists (Stage 2). Usage or budget indicators appear only when the API exposes them.

**Primary navigation — exactly four destinations (AF):**

| Label | Path | Contains |
|---|---|---|
| Workspace | `/workspace` | Conversations; collection selection |
| Documents & Collections | `/documents` | Collections, documents, versions, ingestion jobs |
| Agent Research | `/research` | Research runs, traces, findings |
| Evaluations | `/evaluations` | Overview, comparisons, datasets, runs, **Security Lab** |

- **Security Lab** is an internal view of Evaluations, not a fifth destination. Approved 2026-12-07; this resolves the deferred placement in [Architecture §13](ARCHITECTURE.md#13-deferred-decisions).
- **Collections** are managed inside Documents & Collections and selected in Workspace; they are not a primary route.
- **Observability, model comparisons and experiments** appear inside the section they describe, for example run details in Agent Research or comparisons in Evaluations. They are not separate products.
- **All four destinations are always shown** in the shell (approved 2026-12-07).
  - A destination whose section is not implemented yet is **visibly unavailable**, with a restrained "Coming soon" indication. It is not a functional link and leads to no placeholder page or route.
  - No navigation entry or control may imply functionality that does not exist.
  - The exact initial navigation behavior is finalized, with its acceptance criteria, during TB-004 preparation. This includes the markup and accessibility semantics of unavailable entries.

## 5. Workspace — `/workspace`

**Composition (VD):** three columns.
- **Left:** conversations and collection selection.
- **Center:** conversation with a Markdown answer, inline citations, and a composer with send and stop.
- **Right:** inspector with **Sources**, **Citations** and **Context** tabs.

**Functionality shown (AF):**
- **Modes:** LLM-only and RAG ([Brief §4](PROJECT_BRIEF.md#4-core-product-capabilities)).
- **Model selection** ([ADR-0006](adr/0006-model-registry-and-routing.md), [Architecture §9.5](ARCHITECTURE.md#95-model-selection-and-routing)):
  - **Manual Model Selection** or **Automatic Model Routing**.
  - Selectable models come only from the **Model Registry**, filtered to models eligible for the principal and request; no hard-coded model lists.
  - A manually selected model is never silently switched.
  - Automatic routing shows the routed model after the decision. It respects eligibility, authorization, capability, data-handling policy and budget; budget-aware restrictions and unavailable models are shown as such.
- **Per answer:** the **requested and actual model** and a **safe routing reason** (a policy-level explanation, never prompts, hidden reasoning or internal policy data), plus **measured** token usage, latency and **estimated** cost labeled as estimated.
- **Sources and citations:** authorized sources, citations and retrieved context with source metadata. A citation opens the authorized source, version and chunk.

**Streaming states (AF)** follow the accepted client state machine ([Architecture §5.3](ARCHITECTURE.md#53-state-management-approved), [§6.4](ARCHITECTURE.md#64-streaming-lifecycle-cancellation-and-errors)):

| State | Presentation |
|---|---|
| connecting / streaming | Provisional content, visibly distinct from final content; stop control available; status announced politely (not per token) |
| cancellation requested ("Stopping…") | **Frontend display-only state** (approved 2026-12-07). Shown after an explicit cancel request until the authoritative terminal state is known. It is not a backend execution state and never shown as already cancelled. The final outcome is reconciled with the authoritative run state and may be **completed** if the run finished before the cancellation was processed, cancelled or failed |
| cancelled | Terminal; already-incurred usage shown as measured or estimated |
| disconnected → reconciling | Connection lost; the client reconciles with the authoritative run state before showing a final result. In Stage 3 a disconnect of the run's own stream ends the run server-side as `cancelled (client_disconnected)` unless it had already reached another terminal state, so reconciliation shows that authoritative outcome ([ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14) |
| completed | Validated final message, citations and usage replace provisional content |
| failed | Safe, non-sensitive error message; retry only where supported |

- The UI never implies that closing or aborting the HTTP connection cancels the provider invocation or stops billing. Stopping is the explicit cancel request; a lost or closed stream is shown as a disconnect and reconciled, and provider work already in flight may still complete and be billed.
- Additional states: empty conversation, no collection selected, no sources found (RAG), loading.

**Not shown:** fabricated confidence scores or per-answer quality metrics; quality metrics appear only in Evaluations, from real runs. **PL:** Stage 3 (LLM, routing, streaming), Stage 6 (RAG, citations).

## 6. Documents & Collections — `/documents`

**Composition (VD):**
- page header with **New collection** and **Upload documents** actions;
- a compact summary row of real counts;
- a collections panel;
- an ingestion status area;
- a document table: name, collection, type, size, chunks, status and updated date, with search, filter, sort and pagination as supported;
- a document detail view with version history.

**Functionality shown (AF):**
- **Ingestion:**
  - Ingestion job states come from the backend: queued, processing (upload, extract, chunk, embed, index), completed, failed.
  - Progress appears only where the backend measures and reports it. The frontend never invents percentages or simulates transitions.
  - A failed ingestion shows a safe error and a retry where permitted.
- **Versions:** the **active version** and any **pending replacement version** are shown separately; a replacement becomes active only through the backend's activation.
- **Deletion lifecycle** states as defined by the backend ([Architecture §7.6](ARCHITECTURE.md#76-authorized-deletion-and-cleanup)).
- **Details and history:** authorized document details and version history only.
- **Formats:** PDF with extractable text, Markdown and TXT. DOCX is a planned extension and is not offered until implemented.
- **Permission and empty states:** no collections, no documents, upload not permitted (for example in the demo).

**Not shown:** storage plans or quotas that do not exist, pause or resume of ingestion, unsupported formats. **PL:** Stage 4 (ingestion, versions), Stage 5 (indexing).

## 7. Agent Research — `/research`

**Composition (VD):**
- **Left:** task input, the supported configuration, knowledge scope (authorized collections), permitted tools and run or cancel controls.
- **Center:** nested **execution trace** with **Research findings** (report with citations).
- **Right:** run details, measured usage and cost.

**Functionality shown (AF)** ([Architecture §9.3](ARCHITECTURE.md#93-agent-research-boundaries), [§9.5](ARCHITECTURE.md#95-model-selection-and-routing)):
- **Workflow:**
  - observable workflow steps with status and duration;
  - per-step **model routing decisions** (requested and actual model, safe reason) and **model escalation** as a separate, accounted step;
  - **permitted tool calls**, only allowlisted read-only tools, with safe, validated input and output summaries;
  - **human approval requests** where policy requires them, with approve and reject actions.
- **Run lifecycle:**
  - run states as defined by the backend, including queued, running, completed, failed and cancelled;
  - **budget exhaustion** shown as an explicit terminal reason;
  - **cancellation lifecycle** as in §5;
  - **checkpoint and recovery** states where supported.
- **Usage:** actual token usage, latency and estimated cost per step and per run.
- **Comparison:** single-agent is the default workflow. The single- vs multi-agent comparison is shown as an evaluation experiment, not as a run mode.

**Never shown:** hidden model reasoning or "thinking" content, secrets, unauthorized content, unsafe raw tool payloads. **PL:** Stage 7.

## 8. Evaluations & Security Lab — `/evaluations`

**Composition (VD):**
- internal views: Overview, Comparisons, Datasets, Runs and **Security Lab**;
- KPI cards, comparison tables and charts with metric definitions;
- a recent-runs table.

**Functionality shown (AF)**, the approved experiments ([Brief](PROJECT_BRIEF.md), [Architecture §9.5](ARCHITECTURE.md#95-model-selection-and-routing)):
- LLM-only vs RAG configurations;
- semantic vs hybrid retrieval and reranking;
- cross-model evaluation;
- manual vs rule-based vs LLM-based model routing, and evaluation-driven routing;
- single-agent vs multi-agent comparison;
- security evaluations in the Security Lab, with controlled fixtures only ([Security](SECURITY.md)).

**Metrics:**
- Measured quality, task success, latency, token usage, estimated cost and reliability, where applicable.
- Every result identifies its **dataset version, run and configuration** so it can be reproduced.
- Security results show failed cases and residual risk; a pass rate is **not** a security guarantee.
- Before results exist, views show empty and "not measured" states, never placeholder numbers, trends or deltas.

**PL:** Stage 6 (first comparisons), Stage 8 (evaluation dashboard), Stage 9 (security evaluations).

## 9. Private workspace and public demo (AF)

| Aspect | Private workspace (authenticated) | Public demo (restricted demo principal) |
|---|---|---|
| Data | The owner's authorized collections | Pre-indexed, sanitized or synthetic demo collections only |
| Upload and document changes | As permitted | Not available; controls hidden, with an explanation |
| Indication | — | Persistent, clearly visible "Demo" indicator |
| Limits | Per-principal quotas and budgets | Per-session limits plus a demo-wide budget; exhaustion shown as a clear, non-alarming state |
| Content | Private | No private documents, prompts, traces or personal data, including in screenshots |

No new authentication, subscription or billing requirements are introduced ([Architecture §11.1](ARCHITECTURE.md#111-architectural-security-responsibilities), [§11.3](ARCHITECTURE.md#113-usage-quotas-and-security-audit), [Security](SECURITY.md)).

## 10. Accessibility and responsive behavior

- **Target:** WCAG 2.2 Level AA, as established in [Engineering Standards §2.6](ENGINEERING_STANDARDS.md#26-accessibility-responsiveness-and-performance). It is a target, verified per screen during implementation, not a compliance claim.
- Keyboard-operable primary flows, visible focus (`--ring`), labeled controls, logical heading structure and landmarks; Radix or shadcn primitives instead of custom widgets ([Engineering Standards §2.6](ENGINEERING_STANDARDS.md#26-accessibility-responsiveness-and-performance)).
- Status is never conveyed by color alone (text or icon as well). Streaming status uses a polite live region. Reduced motion is respected.
- Desktop-first; layouts are checked at desktop and narrow widths. The three-column Workspace collapses to a single column with drawers, and panels scroll independently where appropriate.
- Safe Markdown rendering per [Security §5](SECURITY.md#5-application-security).

## 11. Unsupported content in the reference images (UN / IL)

| Shown in the references | Status |
|---|---|
| Primary entries for Collections, Agents, Observability, Playground, Experiments, Analytics, Integrations (MCP), Models & Providers, Projects, Users & Access, API Keys, Settings, Administration | **UN** as primary navigation; relevant content lives inside the four sections. Account settings only once supported |
| Global search, notifications, help menu | **UN** until approved |
| Subscription plan, storage plan or quota cards; "Pro plan" | **UN**; only real budget and usage information |
| Answer confidence, retrieval quality or other per-answer scores; KPI trends and deltas without data | **UN**; only measured evaluation results |
| Web search, URL fetching, code interpreter, Graph RAG, arbitrary tool addition | **UN**; only approved, allowlisted, read-only tools |
| Display of reasoning steps or "Reasoning" token breakdowns implying hidden reasoning | **UN** |
| Anthropic as an embeddings provider | **UN** (not part of the approved embedding setup, [Tech Stack §5](TECH_STACK.md#5-llm-and-embeddings)) |
| Ingestion pause, invented percentages, DOCX | **UN** (DOCX: planned extension) |
| All names, people, projects, documents, models, numbers, dates and results | **IL** |

## 12. Resolved review questions and deferred details

Resolved in the architectural review (2026-12-07):

| Question | Resolution |
|---|---|
| Navigation for sections not yet built | All four destinations shown; unavailable ones visibly marked "Coming soon", without functional links, placeholder pages or extra routes (§4) |
| Accessibility color tokens | `#4F46E5`, `#818CF8`, `#A78BFA` and `#64748B` approved as functional accessibility tokens; the brand palette is unchanged (§3.1) |
| Accessibility standard | WCAG 2.2 Level AA is the project target, stated in [Engineering Standards §2.6](ENGINEERING_STANDARDS.md#26-accessibility-responsiveness-and-performance) |
| "Cancellation requested" | Approved as a frontend display-only state, reconciled with the authoritative backend state; backend state machine and API contract unchanged (§5) |
| Font delivery | Locally bundled Fontsource variable fonts with system fallbacks (§3.2) |

Deferred implementation details:

| Detail | Decided |
|---|---|
| Exact initial navigation behavior, markup and accessibility semantics of unavailable entries, and their acceptance criteria | Decided in the frozen [TB-004 contract](benchmarks/tasks/TB-004.md#public-dom-and-accessibility-contract) and implemented in Task 1.4.3 |
| Verification of actual color combinations and interactive states against WCAG 2.2 AA | During UI implementation, per screen; done for the shell in Task 1.4.3 (rendered states; unused Button variants calculated only) |
| Precise cancellation and reconciliation semantics, including the cancellation endpoint and event delivery | Decided in [ADR-0009](adr/0009-llm-execution-budget-reservation-and-streaming.md) D14 (Block 3.1; [Architecture §6.4](ARCHITECTURE.md#64-streaming-lifecycle-cancellation-and-errors)); implemented in Blocks 3.8 (API) and 3.9 (Workspace) |
| Fontsource package versions, compatibility and license verification | Done in the Task 1.4.3 prerequisites (5.3.1, OFL-1.1) |

## Change log

| Date | Version | Change |
|---|---|---|
| 2026-12-07 | 1.0 | Private design handoff and four reference images (not in the repository) |
| 2026-12-07 | 1.1 | Canonical specification: handoff incorporated with approved architectural clarifications (shell, four destinations, Security Lab in Evaluations, model routing, lifecycle states, demo distinction, no fabricated metrics); palette contrast calculated; unsupported content listed. Review questions resolved: "Coming soon" navigation, functional accessibility tokens, WCAG 2.2 AA target, display-only "Stopping…" state, Fontsource variable fonts. Final architectural acceptance: Approved / Accepted |
| 2026-12-08 | 1.1 | Implementation status and deferred-detail status updated after Block 1.4 (no design change; version unchanged) |
| 2026-12-17 | 1.1 | Streaming disconnect wording and the cancellation deferred detail aligned with ADR-0009 D14 after the architecture documentation audit (no design change; version unchanged) |
