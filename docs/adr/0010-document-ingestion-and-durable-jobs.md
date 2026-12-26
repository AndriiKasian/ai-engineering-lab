# ADR-0010: Document ingestion, durable jobs and local object storage

| Field | Value |
|---|---|
| Decision status | Accepted (Owner-approved design, 2026-12-24; implementation pending, Blocks 4.2–4.7) |
| Document status | Revised 2026-12-24 after the Architect's design findings (AIEL-4.1-DESIGN-FIX); D3 finalized 2026-12-25 in Block 4.3 (cancellation, job-kind-specific expiry and grants corrected before implementation); pending Architect review. Items marked **Approved** were approved by the Owner; items marked **Proposed** are mechanisms chosen here to satisfy an approved requirement and are open to the Architect's review. Nothing in this record is implemented yet. |
| Date | 2026-12-24 |
| Related | [ADR-0001](0001-modular-monolith-api-worker.md) · [ADR-0002](0002-postgresql-primary-data-platform.md) · [ADR-0007](0007-database-roles-schemas-and-privilege-ownership.md) · [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) · [Architecture §7–§8, §10.1](../ARCHITECTURE.md#7-data-and-persistence-architecture) · [Security T09](../SECURITY.md) · [Project Brief §5.1–§5.2](../PROJECT_BRIEF.md#51-knowledge-sources-and-documents) |

## Context

Stage 4 (20 h) delivers secure, durable, versioned document ingestion that ends at an explicit **parsed** state; embeddings, indexing, retrieval and activation are Stage 5. The readiness assessment (task AIEL-4.1-READINESS, checkpoint `dff33b7`) verified that none of the following exists yet: a `knowledge` or `ingestion` module, a storage port, a jobs infrastructure, a worker process or database role, upload handling, PDF extraction, or token-based chunking. It also verified reusable patterns: owner-scoped SQL with a uniform `404`, action-keyed quota counters, owner advisory locks, `FOR UPDATE SKIP LOCKED` recovery and heartbeat thresholds for chat runs, and column-level runtime grants.

Material facts the design must respect:

- Architecture §7.3, §7.5 and §8 fix the principles (activation guard, write-object-first, at-least-once jobs, fencing) and defer the mechanisms to Stage 4.
- Architecture §4.7: no external call inside a database transaction; cross-module writes in one transaction go through the owning module's public interface and are documented.
- The demo has no upload (Brief §8; Security §7).
- `tiktoken` needs encoding files that it downloads at run time (Block 3.1 finding, [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) D5); this is not yet verified to be avoidable.

## Decision

### D1 — Ownership and module boundaries (Approved)

| Concern | Owner |
|---|---|
| Collections, documents, document versions, chunks | `knowledge` module (public interface in `__init__.py` with `__all__`) |
| Validation, extraction, normalization, chunking, processing and step state | `ingestion` module |
| Object storage port and local adapter | shared infrastructure `app.infrastructure.storage` |
| Durable job queue mechanics (claim, lease, heartbeat, fencing, retry) | shared infrastructure `app.infrastructure.jobs`; generic, imports no domain module, handlers are registered by modules |
| Upload quota counters | `identity` (existing action-keyed counters) |

Module boundaries, the public-interface rule and transaction ownership (the use case owns the transaction; repositories never commit) are unchanged. **Proposed:** where one transaction must write rows of several owners (the worker's result commit: version, chunks, step state and job), it calls the owning modules' public interfaces with the caller's session, the precedent of `consume_*_quota` inside chat admission. Import Linter contracts (private `infrastructure`/persistence packages, no cycles, `app.infrastructure.jobs` and `.storage` independent of `app.modules`) are added with each block.

### D2 — Entities, version lifecycle and invariants (Approved; column details Proposed)

- Stable identifiers: UUIDs for collections, documents, versions, chunks and jobs, never reused.
- **Version numbers are allocated monotonically per document** under the document row lock: `documents.last_version_number` is incremented with `UPDATE … RETURNING` in the upload-registration transaction. Numbers are never reused, even after deletion (gaps are allowed). `UNIQUE (document_id, version_number)`.
- A document has **at most one active version, and it belongs to that document**: `documents.active_version_id` is nullable and constrained by a composite foreign key `(id, active_version_id) → document_versions (document_id, id)`. **Stage 4 never sets it**; activation is Stage 5 ([§7.3](../ARCHITECTURE.md#73-document-versioning-and-activation-approved-behavior)).
- **Stage 4 version states** (Approved set; transitions Proposed). Normal path: `uploaded → processing → parsed`. Failure path: `processing → retry_pending → processing` and `processing → failed`; `failed → retry_pending` only by explicit manual retry. Because a claim does not change the version (D3), a worker that crashes between claim and the start of processing leaves the version in `uploaded` or `retry_pending`; the guarded expiry transition therefore also allows `uploaded | retry_pending | processing → retry_pending` (attempts remain) and `uploaded | retry_pending | processing → failed` (attempts exhausted). Any state `→ deleted`. Stage 5 adds `indexed`, `active`, `inactive` and `superseded`. **`parsed` is the Stage 4 endpoint** and is an explicit state, no longer folded into `processing` as [§7.3](../ARCHITECTURE.md#73-document-versioning-and-activation-approved-behavior) previously said.
- **`deleted` is terminal and cannot be resurrected.** (Proposed enforcement) every state change is a conditional update that includes `status <> 'deleted'` and is made under the version row lock; `deleted_at IS NOT NULL` if and only if `status = 'deleted'` (check constraint). Deletion also cancels the version's non-terminal ingestion job in the same transaction (D3), so an obsolete job can neither be claimed nor commit a result.
- A stale or retried job never overwrites a newer state: result commits are fenced (D3).
- The historical citation lifecycle after deletion **remains deferred** to its planned stage (Stage 4–6); Stage 4 creates no citations.

### D3 — Durable jobs (Approved parameters; mechanism Proposed)

PostgreSQL queue; a **separate worker process** from the same codebase; no external queue.

| Parameter | Value |
|---|---|
| Claim | One atomic statement: select the next eligible row with `FOR UPDATE SKIP LOCKED` and update it in the same statement |
| Lease | 60 s |
| Heartbeat | every 10 s |
| Attempts | 3 in total (`max_attempts`): the first run and two retries |
| Backoff | 5 s after the first failed attempt, 30 s after the second |
| Time source | **Database time only** (`clock_timestamp()`); no worker clock decides a lease, a due time or an expiry |
| Fencing | `fencing_token bigint`, incremented by every claim, never decreased or reset |

**Proposed table** `jobs` (shared infrastructure): `id`, `kind` (`ingest_version`, `cleanup_version`, `cleanup_orphans`), `subject_id` (an opaque UUID, no cross-module foreign key), `status` (`queued`, `running`, `succeeded`, `failed`, `cancelled`), `attempts`, `max_attempts`, `run_after`, `lease_expires_at`, `heartbeat_at`, `fencing_token`, `failure_code`, `created_at`, `finished_at`. Check constraints: `(status = 'running') = (lease_expires_at IS NOT NULL)` (a lease exists exactly while a job runs, so a job can leave `running` only through a transaction that clears it); `attempts <= max_attempts`; `fencing_token >= 0`; a terminal job has `finished_at`; a failed job has a `failure_code`; only a running job has a heartbeat. **One job per `(kind, subject_id)` for ever** (a unique index; manual retry reuses the row), and at most one *active* job of a kind without a subject (orphan cleanup). The queue stores no payload and no executable content: a job is a kind and an opaque subject ID, and handlers are registered by the worker process.

**Claim (job-only).** A claim considers **only due queued jobs with attempts below `max_attempts`**: `status = 'queued' AND run_after <= clock_timestamp() AND attempts < max_attempts`. It sets `status = 'running'`, `attempts = attempts + 1`, `fencing_token = fencing_token + 1` and `lease_expires_at = clock_timestamp() + 60 s`, and returns the token. It never claims a `running` job, even one whose lease expired, and it touches no other table. **Heartbeat (job-only):** a conditional update `WHERE id = :id AND fencing_token = :t AND status = 'running' AND lease_expires_at > clock_timestamp()` that extends the lease; zero rows means the lease is lost, and the worker stops, kills its parser and commits nothing.

**Expiry of running jobs (guarded transition, not a claim; job-kind-specific).** A recovery sweep in the worker finds `status = 'running' AND lease_expires_at <= clock_timestamp()` candidates without locks, then for each one runs a transaction that takes the **subject lock first (for kinds that have a subject) and the job lock after it** (the order below), and re-verifies under the locks that the job is still `running`, the lease is still expired by database time and the fencing token is unchanged. The transition then depends on the kind:

- **`ingest_version`** (the version must be live): if `attempts < max_attempts`, job → `queued` with `run_after = clock_timestamp() +` the backoff for that attempt number (5 s after attempt 1, 30 s after attempt 2), lease cleared, and the version → `retry_pending`; otherwise job → `failed` (`lease_expired`) and the version → `failed`. Job and version change **atomically**. A job whose version is already deleted is instead **cancelled** (lease cleared) and its version is left untouched.
- **`cleanup_version`** (the version must be deleted): the **job only** is requeued with the backoff or, when exhausted, failed (`lease_expired`). The deleted version is never touched, so its state and the outstanding storage accounting (`object_removed_at` still unset) stay exactly as they were.
- **`cleanup_orphans`** (no subject): **job-only** transitions; no version or other table is looked up.

A subject that is not in the state the kind requires, other than a deleted version of an ingestion job, fails the job (`subject_state_invalid`, or `subject_missing`) without touching the subject. The attempt consumed by a crash counts: a crash between claim and the start of processing uses one of the three attempts, and the version (still `uploaded` or `retry_pending`) is moved by this transition.

**Worker start and result commits (all fenced).** Each transaction takes the subject lock (when the kind has a subject), then the job lock, and verifies inside the transaction that the job is `running`, its `fencing_token` equals the worker's, its lease is unexpired by database time, and the target state is right: **an ingestion job requires a non-deleted version; a deletion-cleanup job requires a deleted version**. Only then does it write. The first fenced step moves the version `uploaded | retry_pending → processing`; the success commit writes the chunks and the version `parsed` and the job `succeeded`. **Every verdict on a lease is taken after the row lock is held**: taking the job lock is a statement of its own and the lease is judged by a later statement of the same transaction (a row that was only locked, not changed, by another transaction is not re-evaluated, so a clock read in the locking statement could predate the wait). The same holds for the heartbeat (lock, then guarded renewal) and for expiry. The first fenced step is fenced for every kind, a job-only kind included. **A successful ingestion requires its own version to be `parsed`**, checked in the result transaction after the completion step and before the job is marked `succeeded`; otherwise the transaction is rolled back and the job fails (`completion_invalid`, no retry) under the failure policy below. If any check fails nothing is written. The same rule gives **atomic job and version states on retry and terminal failure**: a transient failure commits job → `queued` with the backoff and version → `retry_pending`; an exhausted attempt count or invalid input commits job → `failed` and version → `failed`, in one transaction.

**Failure classification.** Invalid input (unsupported or spoofed content, encrypted PDF, any D6 limit exceeded) fails the version at once with a coded reason and no retry. **Confirmed** parser resource-limit failures (D5) are non-retryable in the same way. Transient infrastructure failures (storage read, database, lost connection, an unexplained abnormal child exit) use the bounded retries above.

**Manual retry** requires a `failed` job whose version is `failed` and **not deleted**. One transaction (locks in the order below) verifies both, then moves the same job row to `queued` with `attempts = 0` (a new three-attempt cycle), `run_after = clock_timestamp()` and the failure code cleared, and the version to `retry_pending`. It **never touches `fencing_token`**: the next claim increments it, so a worker from before the retry stays fenced out.

**Deletion and obsolete jobs (the application role never touches a lease).** Deletion of a version, document or collection sets `deleted_at` and `status = 'deleted'`, **cancels the version's `queued` ingestion job** (`status = 'cancelled'`, which needs no lease change) and enqueues a `cleanup_version` job, in one transaction as `aiel_app`. A **`running` job is not cancelled by `aiel_app`**: clearing its lease would need a privilege on the lease columns, which only the worker role holds, and the `running`/lease constraint is never weakened. Instead:

- **immediately**, a deleted version prevents any further ingestion result commit: every fenced step re-reads the version under its lock and sees it deleted;
- the **current worker** observing the deletion (at its start step or at its result commit) **cancels its own job and clears the lease** in that guarded transaction (`status = 'cancelled'`, `failure_code = subject_deleted`), leaving the version untouched;
- if no worker observes it (it crashed or is slow), **recovery** cancels the **expired obsolete** job the same way after the lease expires.

So an obsolete ingestion job can never revive a deleted version, and a cancelled or obsolete job produces no result.

**Cleanup jobs.** A `cleanup_version` job requires a deleted target and is guarded by its current lease and fencing token at each step. Chunks are deleted in bounded batches, each batch a short fenced transaction (version lock, then job lock, verification, delete). The object is then unlinked **outside any transaction** (the key is registered and never reused, so this is safe and idempotent; an already absent file counts as removed). Only after that confirmation does a fenced transaction set `object_removed_at` on the version. **The stored-byte quota (D6) is released only by `object_removed_at`**, never by deletion alone, and a worker whose lease expired can neither delete chunks nor record removal.

**Lock ordering** (**Proposed**, one global order for every transaction that locks more than one row): knowledge owner advisory lock → collection → document → storage-key advisory lock (D4) → version → job → chunks. Every application transaction that writes knowledge rows (upload registration, deletion, manual retry) takes the owner lock first. Claim and heartbeat lock the job row only and never another row. Worker transactions that lock several rows (start, result, failure, expiry, cleanup) take version, then job, which is a suffix of the global order. No path takes any two of these in the opposite order. The knowledge owner lock uses its own namespace (not the chat owner lock), so it does not touch the fixed lock order of chat admission.

**Least-privilege roles** (Approved; grants Proposed). `aiel_worker` is a separate login role with its own credential (`AIEL_WORKER_DATABASE_URL`), provisioned beside `aiel_migrator` and `aiel_app` ([ADR-0007](0007-database-roles-schemas-and-privilege-ownership.md) follow-up). Grants are column-level and explicit:
- no access to identity, quota, budget, conversation or security-audit tables; no `TRUNCATE`, no DDL;
- `jobs`: `SELECT`; `UPDATE (status, attempts, run_after, lease_expires_at, heartbeat_at, fencing_token, failure_code, finished_at)` (the only role that can change the lease and fencing columns);
- `document_versions`: `SELECT`; `UPDATE (status, failure_code, page_count, parsed_at, chunking_config, object_removed_at)`. **`object_removed_at` is the only cleanup-related column the worker may update**; it cannot update `deleted_at`, `storage_key`, `size_bytes` or ownership columns;
- `chunks`: `SELECT`, `INSERT`, `DELETE`; step state: the columns it needs;
- collections and documents: `SELECT` only.

`aiel_app` **cannot forge fencing tokens or lease fields** by `INSERT` or `UPDATE`: its `INSERT` on `jobs` is limited to `id`, `kind` and `subject_id` (everything else takes its default: `status = 'queued'`, `attempts = 0`, `max_attempts = 3`, `fencing_token = 0`, no lease); its `UPDATE` is limited to `status`, `attempts`, `run_after`, `failure_code` and `finished_at` (manual retry and the cancellation of a *queued* job); it has no privilege on `lease_expires_at`, `heartbeat_at` or `fencing_token`. It also receives `SELECT` and `UPDATE (status, failure_code)` on `document_versions`, the minimum for the manual retry of a failed version. The check constraints above make a forged `running` state impossible without a lease. Every grant and every denial is verified by an integration test as the real role.

**Worker runtime (Block 4.3).** A separate process (`python -m app.main_worker`) with the credential `AIEL_WORKER_DATABASE_URL`, required only by the worker. Handlers are registered **explicitly, by job kind**; the worker **claims only kinds that have a registered executable handler** and never reports success for a missing or placeholder handler. The production handlers (upload registration, storage cleanup, parsing) belong to Blocks 4.4 and 4.5; until then the worker registers the kinds (so expired and obsolete jobs are recovered) and no handlers. Initial settings, all positive and configurable: concurrency 1, queue poll 1 s, recovery sweep 5 s, bounded shutdown wait 30 s. Heartbeats run on a task of their own, independent of the handler. No transaction stays open while a handler runs. On shutdown the worker stops claiming (a claim already in flight when the signal arrives is not started), waits at most the bounded time, then cancels; unfinished work stays `running` and is recovered through lease expiry. The timeout bounds the graceful wait of cooperative handlers; it is not an unconditional process-exit guarantee for blocking or cancellation-resistant code, whose final bound is the process manager's kill deadline. Handlers must be cooperative (`await`) so the event loop keeps heartbeating; blocking or CPU-bound work runs in a subprocess (the parser, Block 4.5).

### D4 — Upload, storage and registration (Approved; mechanisms Proposed)

- **Multipart upload** of exactly one file, **bounded before and during multipart parsing**: an ASGI limit on the upload path (the pattern of `ChatRequestBodyLimit`) rejects a **declared** body above the file limit plus a fixed framing allowance before any body byte is read, and enforces the same limit **incrementally** on streamed or chunked bodies as bytes arrive. The multipart framing is bounded (part header size, a fixed number of parts): the body must contain exactly one file part and no other part, otherwise it is rejected. The whole upload is **never buffered in memory**: bytes are streamed to a temporary file.
- **Order of checks (upload-order guarantee).** The route declares **no form or file parameter**; the target collection is in the path. A request is processed strictly in this order, before any multipart byte is parsed: (1) authenticate; (2) authorize the collection for the caller (demo principals are refused here); (3) acquire upload capacity (D6); (4) consume the upload-attempt quota in its own short transaction; (5) only then read and parse the multipart stream. A refusal at an earlier step reads no body and consumes nothing at a later step.
- **Local storage adapter** behind the storage port: **opaque keys** (random UUID, never derived from the user's filename or an owner), a configured root outside the repository, owner-only permissions, never served directly. Temporary files live in a separate `tmp/` area; final objects in an `objects/` area. The user's filename is stored only as sanitized display text. **A key is never reused or overwritten**: the final move uses exclusive creation (a hard link that fails if the name exists, then removal of the temporary name), and `document_versions.storage_key` is unique.
- **SHA-256** of the stored bytes and the byte size are computed while streaming and recorded on the version.
- **Upload sequence:** capacity and quota as above; stream to a temporary file under the **120 s upload deadline**, counting bytes, hashing and validating content (D6); move to the final key; then **one short registration transaction** (below). **No database transaction is open during the transfer, the move or any parsing.**
- **Registration transaction** (locks in the global order of D3). It **reauthorizes and rechecks target state** because time has passed: the owner still owns the collection; the collection and (for a new version) the document are not deleted. It checks the stored-byte quota (D6) under the knowledge owner lock, takes the **per-key advisory lock** (`pg_advisory_xact_lock` on a hash of the key), and **verifies under that lock that the final path exists as a regular file** (not a symlink) of the expected size. Only then does it allocate the version number, insert the version as `uploaded` and insert the ingestion job (job enqueue is transactional with the state change, [§7.5](../ARCHITECTURE.md#75-consistency-boundaries)). A failed check aborts the transaction; the upload fails with a retryable error and a new key is used on retry.
- **Orphans (Approved requirement: grace period, coordinated registration and cleanup, reference recheck; mechanism Proposed; no tombstone).** An orphan is a final object that no version references. The `cleanup_orphans` job removes an object only when all of these hold:
  1. its age (file modification time against the host clock, on the single local host; the grace period is far larger than any plausible skew) exceeds the **grace period of 15 minutes**, which is longer than the upload deadline;
  2. in a short transaction it takes the **same per-key advisory lock** as registration;
  3. **under that lock** it rechecks that no `document_versions` row references the key;
  4. **under that lock** it unlinks the file, then commits and releases the lock.

  The registration and the cleanup are therefore serialized per key. Either the reference is committed first, and the cleanup's recheck sees it and leaves the object; or the cleanup unlinks first, and the registration's existence check under the lock fails, so **no reference to a missing object is ever committed**. The only I/O performed inside these transactions is a bounded local metadata check (`lstat`) and a local `unlink`; **no data transfer, no parsing and no remote storage call ever happens while a transaction is open** (a remote storage adapter in Stage 10 must revisit this rule).
- **Abandoned temporary files are handled separately.** Files in `tmp/` are never registered and have no database reference. The `cleanup_orphans` job removes a temporary file older than the **temporary-file age limit** (initially 10 minutes, longer than the 120 s upload deadline, so no live upload can own it), without the key lock. A normal upload removes its own temporary file on success and on every failure path.
- **Deletion cleanup:** described under D3: a deleted version's chunks and object are removed by a fenced `cleanup_version` job; the original is never removed by the orphan job because it is referenced by the (deleted) version row until `object_removed_at` is set.

### D5 — Formats, dependencies, chunking and parser limits (Approved; details Proposed)

- Formats: **PDF with extractable text, Markdown and TXT**. DOCX and other formats stay out of scope.
- **Approved dependencies**, each added only in its implementation block and subject to dependency validation (floor, cap, lock review, `pip-audit`, [ADR-0009](0009-llm-execution-budget-reservation-and-streaming.md) D20): `python-multipart` (Block 4.4), `pypdf` and `tiktoken` (Block 4.5). No others.
- **Initial chunk configuration:** tokenizer `cl100k_base`, **512 tokens**, **64 overlap**, structure-aware splitting (Markdown headings and paragraphs; PDF pages), **deterministic ordinals** (0-based, contiguous per version), and **provenance** per chunk: page (PDF) and heading path (Markdown). **Proposed:** a chunk never spans a PDF page; overlap applies only inside one section or page. The tokenizer name, library version, encoding checksum, token size, overlap and splitter version are **recorded on the version** (`chunking_config`), so the configuration of every chunk set is reproducible. These are initial values, **not an optimized or validated configuration**; no claim of retrieval quality is made.
- **Tokenizer provisioning.** `tiktoken` downloads encoding files at run time unless they are already cached (Block 3.1 finding). The `cl100k_base` encoding is therefore **provisioned before runtime**: a pinned encoding file with a recorded checksum is placed in the cache directory during environment setup, and the worker never fetches it. Block 4.5 must **verify offline operation** (the worker tokenizes with the network unavailable) before the dependency is accepted. Not verified yet.
- **Parser limits (Approved values):** **CPU 60 s, memory 512 MiB, wall-clock timeout 120 s**, enforced on the parser subprocess (D6). A **confirmed** resource-limit failure (the child's CPU-limit signal, a memory-limit error, or the parent's own timeout) is **non-retryable** (D3). **Block 4.5 verifies that each limit is actually enforced** on the supported platforms with tests that exceed it; until then these are planned controls. Platform limitations are documented in [Security §9](../SECURITY.md): address-space limits are not reliable on macOS, and a limit that cannot be enforced on a platform is reported, never assumed.

### D6 — Limits, quotas and parser safety (Approved values; mechanisms Proposed)

All values are **configurable settings** with these initial defaults:

| Limit | Initial value |
|---|---|
| File size | 10 MiB |
| PDF pages | 300 |
| Extracted text | 2 MiB |
| Chunks per version | 2000 |
| Upload attempts per private user | 20 per day |
| Registered stored bytes per private user | 100 MiB, **including data pending cleanup** |
| Upload deadline | 120 s |
| Concurrent uploads | 2 per principal and 4 in total **per API process** |
| Orphan grace period | 15 minutes |
| Parser CPU / memory / wall clock | 60 s / 512 MiB / 120 s |

- **Demo uploads are rejected** on every upload route (the demo principal has no upload capability), at step 2 of the D4 order.
- **Upload capacity:** an in-process limiter (2 per principal, 4 total, per API process), acquired without waiting; a refusal is a retryable `429` that consumes no quota. **It bounds one process only. Cross-process or multi-instance concurrency is not enforced and is not claimed**; the per-user quotas below are what bound several processes.
- **Upload-attempt quota:** the existing identity quota counters with a new action (for example `document_upload`), consumed atomically at step 4 of the D4 order, before the body is parsed; an attempt counts even if validation later fails, and nothing is refunded.
- **Stored-bytes quota (concurrency-safe):** the registration transaction takes the knowledge owner advisory lock, sums `size_bytes` of the owner's versions whose `object_removed_at IS NULL` (deleted versions count until their object is physically removed), and registers only if the sum plus the new file stays within the limit. **Concurrent registrations of one owner are serialized by that lock.** An early refusal from `Content-Length` is an optimization; the transaction decides. **Quota is released only when `object_removed_at` is set**, i.e. after confirmed removal (D3).
- **Bounded upload resource use:** streamed to disk, byte-counted and hash-computed incrementally, never buffered whole; the declared and streamed body limits, the exactly-one-file rule, the 120 s deadline and the capacity limiter bound memory, disk, sockets and time.
- **Content validation, not only MIME or filename:** extension and declared type are hints. The API checks content while streaming: a PDF must begin with `%PDF-`; a Markdown or TXT file must decode as strict UTF-8 (incrementally) and contain no NUL bytes. The worker re-validates by parsing (page count read before text extraction, encrypted PDFs rejected, extracted-text and chunk caps enforced).
- **Parser confinement:** the worker runs the parser in a **subprocess** (isolated interpreter, an empty environment allowlist: no `AIEL_*` variables, no database URL or API key, **sensitive environment data stripped**), with an OS CPU-time limit, an address-space limit, a file-descriptor limit, the wall-clock timeout (D5) and a cap on the size of its output. The parent keeps heartbeating while the child runs and kills it when the lease is lost or the deadline passes. Input is passed as bytes on standard input; output is bounded JSON. **This is not a security sandbox** (see [Security §9](../SECURITY.md)).

### D7 — Stage 4 block breakdown (Approved; total unchanged at 20 h)

| Block | Hours |
|---|---:|
| 4.1 Ingestion Architecture & Design | 2 |
| 4.2 Knowledge Schema & Collections | 3 |
| 4.3 Durable Jobs & Background Worker | 3.5 |
| 4.4 Secure Upload, Storage & Versioning | 3.5 |
| 4.5 Parsing, Normalization & Chunking | 4 |
| 4.6 Documents & Collections UI | 2.5 |
| 4.7 Integrated Verification | 1.5 |
| **Total** | **20** |

The Documents UI is **desktop-first** on the existing basic responsive navigation; there is no separate mobile-optimization workstream.

## Verified controls and planned controls

Nothing in this ADR is implemented. Every control below is **planned** until its block verifies it with the named test type; [Security §9](../SECURITY.md) records the status and the residual risks.

## Alternatives considered

| Alternative | Why not chosen |
|---|---|
| Redis, Celery or another queue; cloud object storage | Out of approved scope; a PostgreSQL queue meets the approved at-least-once model with transactional enqueue (ADR-0002) |
| Parse inside the API request or an in-process background thread | Long, memory-hungry work competes with request handling; ADR-0001 requires a separate worker |
| Worker clock for leases | Clock skew could let two workers believe they hold a lease; database time is the single source |
| Reset fencing on manual retry | A pre-retry stale worker could commit after the retry; the token must only increase |
| Delete orphans after an age check only | A slow upload could be registered just after the check and lose its object; the shared per-key lock, the existence check at registration and the recheck and unlink at cleanup close that window |
| A tombstone table to mark objects removed by cleanup | An extra table with its own pruning and a new state to reason about; holding the per-key lock across the existence check and the unlink gives the same guarantee with bounded local metadata and unlink operations only |
| A claim that also takes over expired running jobs | It would make the claim a multi-table operation that must change version state; keeping the claim job-only and doing expiry as a guarded transition preserves the lock order |
| Reuse the chat owner lock for uploads | Needless contention with chat admission and a risk to its fixed lock order; a separate namespace keeps both orders independent |
| Store the file in PostgreSQL | Conflicts with the accepted object-storage split (Architecture §7.1) and bloats backups |

## Rationale and trade-offs

The design reuses patterns already verified in Stage 3 (owner advisory locks, `SKIP LOCKED`, conditional state updates, column-level grants) instead of adding a framework. Costs: a second database role and credential to provision; a parser subprocess that is **not** a security sandbox (see residual risks); and a mild loss of retrieval fidelity because chunks do not cross pages. Holding a per-key lock across a local `lstat` or `unlink` is a deliberate, bounded exception to "no I/O in a transaction".

## Consequences

- **Positive:** explicit invariants (monotonic versions, one active version per document, no resurrection, fenced commits, race-free orphan cleanup); the deferred items of Architecture §7.3, §7.5, §8.3 and §13 are decided; Stage 5 starts from a `parsed` version with provenance-bearing chunks.
- **Negative:** more tables and a role to maintain; `parsed` data is stored before any embedding exists.
- **Follow-up obligations:** a test for each invariant in its block (due-only claim; guarded expiry with backoff and exhaustion; a crash between claim and processing; stale-token commit; deleted version never revived by an obsolete job; manual retry keeps fencing and refuses a deleted version; cleanup fenced by lease and token; quota released only after confirmed removal; concurrent upload quota; registration versus orphan-cleanup race; upload check order and limits; parser limits and malformed files; column privileges of `aiel_app` and `aiel_worker`; two-owner isolation); Import Linter contracts for the new modules; provisioning of `aiel_worker` in `infra/postgres/initdb`; pinned offline tokenizer provisioning (D5); dependency validation of `python-multipart`, `pypdf` and `tiktoken`.

## Unresolved decisions

None of these blocks Block 4.2. All are deferred, not undecided: each has an owner stage.

1. **Worker concurrency** (number of parallel jobs, sweep and orphan-cleanup intervals): Block 4.3.
2. **Verified enforcement of the parser limits and of offline tokenization** on the supported platforms: Block 4.5 (planned controls until then).
3. **Temporary-file age limit** (initially 10 minutes) and the orphan-cleanup schedule: Block 4.4, adjustable settings.
4. **Demo collection population** without upload: Stage 5 or later, not a Stage 4 decision.
5. **Citation lifecycle after deletion**: deferred, Stage 4–6.

## Related documentation

[Architecture §4.7](../ARCHITECTURE.md#47-transaction-ownership) · [§7.3](../ARCHITECTURE.md#73-document-versioning-and-activation-approved-behavior) · [§7.5](../ARCHITECTURE.md#75-consistency-boundaries) · [§8](../ARCHITECTURE.md#8-background-processing) · [§10.1](../ARCHITECTURE.md#101-document-upload-ingestion-and-version-activation) · [Security](../SECURITY.md) · [Tech Stack §6](../TECH_STACK.md) · [Implementation Roadmap, Stage 4](../IMPLEMENTATION_ROADMAP.md) · [Decision Index](DECISION_INDEX.md)
