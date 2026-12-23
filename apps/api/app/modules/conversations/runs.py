"""Run admission: idempotency, context assembly and atomic admission (Task 3.8.2).

ADR-0009 D9, D11, D14 and the Block 3.8 implementation record (C5-C7). One
submission goes through:

1. **Limits and fingerprint:** the user message's UTF-8 size per principal kind
   (``message_too_large``) and the SHA-256 fingerprint of the canonical request.
2. **Snapshot** (one short ``REPEATABLE READ`` read-only transaction): the
   conversation must belong to the principal (``conversation_not_found``); an
   earlier run with the same ``client_request_id`` decides at once
   (``run_exists`` with its ID for the same fingerprint, else
   ``idempotency_key_reused``); the conversation's last message position and the
   completed exchanges that fit the assembled-input budget are read from the
   same snapshot.
3. **Routing:** ``ChatExecutor.route`` on the assembled request (no writes, no
   quota). The routing decision is the server's own; the client sent only a
   selection (R9).
4. **Admission** (``ChatExecutor.admit``, transaction 1): the executor verifies
   the decision by replay and checks the provider is configured; then, first in
   the transaction, this module's prelude takes the owner's advisory lock and
   re-checks, in this order, that the conversation is still the owner's and not
   deleted (``conversation_not_found``), idempotency, the conversation's active run, the
   owner's active-run limit and the context boundary
   (``conversation_changed`` if any message was added since the snapshot); it
   inserts the run and the user message, and the executor consumes the run
   quota, inserts attempt 1 and reserves the budget. Any refusal or error rolls
   all of it back.

A uniqueness violation that slips past the lock (a writer without it) is mapped
after the rollback, idempotency first: an existing run with the same key wins
over ``run_in_progress`` and ``conversation_changed``.

Deletion (``delete_conversation``) takes the same owner lock first, so it and
admission of one owner are serialized: it rechecks ownership, deletion state and
active runs inside its transaction, then sets ``deleted_at``. Whichever commits
first decides: a run admitted first makes deletion ``conversation_run_active``;
a deletion first makes admission ``conversation_not_found``.

No provider call happens here, and no transaction spans routing or execution.
Execution and streaming are Task 3.8.3.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.llm.contracts import LLMRequest, Message
from app.infrastructure.llm.registry import PrincipalKind
from app.infrastructure.llm.router import (
    AutomaticSelection,
    ManualSelection,
    RoutingDecision,
    Selection,
)
from app.modules.conversations.execution import (
    AdmissionRefusedError,
    AdmittedAttempt,
    ChatExecutor,
    ExecutionPolicy,
    Principal,
)
from app.modules.conversations.infrastructure.conversations import (
    Owner,
    get_conversation,
    soft_delete_conversation,
)
from app.modules.conversations.infrastructure.runs import (
    NewRun,
    active_run_in_conversation,
    active_runs_of_owner,
    history_within,
    insert_run,
    insert_user_message,
    last_position,
    lock_owner,
    run_by_key,
)
from app.modules.conversations.prompts import CHAT_PROMPT_VERSION, CHAT_SYSTEM_PROMPT
from app.modules.identity import (
    BudgetExceededError,
    DemoPrincipal,
    PrivatePrincipal,
    QuotaExceededError,
)

FINGERPRINT_VERSION: Final = 1
_ACTIVE_RUN_CONSTRAINT: Final = "uq_chat_runs_one_active_per_conversation"
_POSITION_CONSTRAINT: Final = "uq_chat_messages_conversation_id_position"
# Stale runs of the conversation recovered before a new submission is admitted.
_RECOVERY_LIMIT: Final = 5
_REPEATABLE_READ: Final = text(
    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
)


class RunAdmissionRefusedError(Exception):
    """The submission is refused; ``code`` is safe, nothing was kept."""

    def __init__(
        self,
        code: str,
        *,
        retry_after: int | None = None,
        run_id: uuid.UUID | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after
        self.run_id = run_id


@dataclass(frozen=True, slots=True)
class RunSubmission:
    """What a client may submit (R9): a key, the message and a selection."""

    client_request_id: uuid.UUID
    message: str
    selection: Selection


@dataclass(frozen=True, slots=True)
class RunLimits:
    private_message_max_bytes: int
    demo_message_max_bytes: int
    private_active_runs: int
    demo_active_runs: int


@dataclass(frozen=True, slots=True)
class AdmittedRun:
    """A run admitted with its first attempt (ready for Task 3.8.3 execution)."""

    run_id: uuid.UUID
    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    context_through_position: int
    prompt_version: str
    decision: RoutingDecision
    attempt: AdmittedAttempt
    request: LLMRequest


@dataclass(frozen=True, slots=True)
class _Snapshot:
    last_position: int
    history: list[tuple[str, str]]


def owner_of(principal: Principal) -> Owner:
    if isinstance(principal, PrivatePrincipal):
        return Owner(kind="private", id=principal.user_id)
    if isinstance(principal, DemoPrincipal):
        return Owner(kind="demo", id=principal.session_id)
    raise TypeError("a PrivatePrincipal or DemoPrincipal is required")


def _selection_fields(selection: Selection) -> dict[str, str | None]:
    if isinstance(selection, ManualSelection):
        return {"mode": "manual", "model_key": selection.model_key, "policy": None}
    if isinstance(selection, AutomaticSelection):
        return {
            "mode": "automatic",
            "model_key": None,
            "policy": selection.policy.value,
        }
    raise TypeError("unknown selection")


def request_fingerprint(
    owner: Owner, conversation_id: uuid.UUID, submission: RunSubmission
) -> bytes:
    """SHA-256 of the canonical request (ADR-0009 D14).

    Canonical JSON (sorted keys, no whitespace, UTF-8, the message exactly as
    submitted) of: format version, principal kind and ID, conversation, message
    and selection. The client request ID is the key, not part of the payload.
    """
    canonical = {
        "v": FINGERPRINT_VERSION,
        "principal_kind": owner.kind,
        "principal_id": str(owner.id),
        "conversation_id": str(conversation_id),
        "message": submission.message,
        "selection": _selection_fields(submission.selection),
    }
    encoded = json.dumps(
        canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return hashlib.sha256(encoded).digest()


def assemble_request(history: list[tuple[str, str]], message: str) -> LLMRequest:
    """The system prompt, the completed exchanges (oldest first), the new message."""
    messages: list[Message] = []
    for user, assistant in history:
        messages += [Message("user", user), Message("assistant", assistant)]
    messages.append(Message("user", message))
    return LLMRequest(instructions=CHAT_SYSTEM_PROMPT, messages=tuple(messages))


def _existing_outcome(
    fingerprint: bytes, existing_id: uuid.UUID, existing: bytes
) -> RunAdmissionRefusedError:
    if existing == fingerprint:
        return RunAdmissionRefusedError("run_exists", run_id=existing_id)
    return RunAdmissionRefusedError("idempotency_key_reused")


def _constraint(error: IntegrityError) -> str | None:
    diagnostic = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    return diagnostic if isinstance(diagnostic, str) else None


class ConversationDeletionRefusedError(Exception):
    """The deletion is refused; ``code`` is ``conversation_not_found`` (unknown,
    foreign or already deleted: one answer) or ``conversation_run_active``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def delete_conversation(
    session_factory: async_sessionmaker[AsyncSession],
    owner: Owner,
    conversation_id: uuid.UUID,
) -> None:
    """Logically delete one of the owner's conversations without an active run.

    One transaction, the owner's advisory lock first (the order admission
    uses), then the recheck of ownership and deletion state, the refusal of any
    ``admitted`` or ``streaming`` run (a stale one included: deletion never
    recovers or settles runs; the existing recovery triggers do that), and the
    update. Messages, runs, attempts, usage, reservations and quota counters are
    not touched.
    """
    async with session_factory() as session, session.begin():
        await lock_owner(session, owner)
        if await get_conversation(session, conversation_id, owner) is None:
            raise ConversationDeletionRefusedError("conversation_not_found")
        if await active_run_in_conversation(session, conversation_id):
            raise ConversationDeletionRefusedError("conversation_run_active")
        if not await soft_delete_conversation(session, conversation_id, owner):
            raise ConversationDeletionRefusedError(  # pragma: no cover - locked
                "conversation_not_found"
            )


class ChatRunAdmission:
    """Admits runs; execution and streaming follow in Task 3.8.3."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        executor: ChatExecutor,
        policy: ExecutionPolicy,
        limits: RunLimits,
    ) -> None:
        """``policy`` must be the executor's: its assembled-input cap bounds
        the context, and admission enforces the same cap again."""
        self._sessions = session_factory
        self._executor = executor
        self._policy = policy
        self._limits = limits

    def _message_limit(self, owner: Owner) -> int:
        if owner.kind == "private":
            return self._limits.private_message_max_bytes
        return self._limits.demo_message_max_bytes

    def _active_limit(self, owner: Owner) -> int:
        if owner.kind == "private":
            return self._limits.private_active_runs
        return self._limits.demo_active_runs

    async def _snapshot(
        self,
        owner: Owner,
        conversation_id: uuid.UUID,
        submission: RunSubmission,
        fingerprint: bytes,
        budget: int,
    ) -> _Snapshot:
        async with self._sessions() as session, session.begin():
            await session.execute(_REPEATABLE_READ)
            if await get_conversation(session, conversation_id, owner) is None:
                raise RunAdmissionRefusedError("conversation_not_found")
            existing = await run_by_key(
                session, conversation_id, submission.client_request_id
            )
            if existing is not None:
                raise _existing_outcome(
                    fingerprint, existing.id, existing.request_fingerprint
                )
            position = await last_position(session, conversation_id)
            history = await history_within(session, conversation_id, budget)
        return _Snapshot(last_position=position, history=history)

    async def admit(
        self,
        principal: Principal,
        conversation_id: uuid.UUID,
        submission: RunSubmission,
    ) -> AdmittedRun:
        """Admit a run or raise ``RunAdmissionRefusedError`` (see the module docs)."""
        owner = owner_of(principal)
        message_bytes = len(submission.message.encode())
        if message_bytes > self._message_limit(owner):
            raise RunAdmissionRefusedError("message_too_large")
        fingerprint = request_fingerprint(owner, conversation_id, submission)
        max_input = self._policy.limits_for(PrincipalKind(owner.kind)).max_input_bytes
        budget = max_input - len(CHAT_SYSTEM_PROMPT.encode()) - message_bytes
        snapshot = await self._snapshot(
            owner, conversation_id, submission, fingerprint, budget
        )
        # Lazy recovery trigger (D14): a stale run of this conversation would
        # otherwise block it. The key, ownership and context were decided above
        # and recovery changes neither (it adds no message); transaction 1 still
        # re-checks everything under the owner lock.
        await self._executor.recover_runs(
            limit=_RECOVERY_LIMIT, conversation_id=conversation_id
        )
        request = assemble_request(snapshot.history, submission.message)
        try:
            decision = await self._executor.route(
                principal, submission.selection, request
            )
        except AdmissionRefusedError as refused:
            raise RunAdmissionRefusedError(refused.code) from None

        run_id = uuid.uuid4()
        selection = _selection_fields(submission.selection)
        user_message: list[uuid.UUID] = []

        async def prelude(session: AsyncSession, attempt: AdmittedAttempt) -> None:
            # The attempt belongs to this run: the application-enforced link
            # that replaces a foreign key (C2).
            if attempt.run_id != run_id or attempt.attempt_number != 1:
                raise RuntimeError("attempt does not belong to the new run")
            await lock_owner(session, owner)
            # Under the lock: a deletion committed since the snapshot wins.
            if await get_conversation(session, conversation_id, owner) is None:
                raise RunAdmissionRefusedError("conversation_not_found")
            existing = await run_by_key(
                session, conversation_id, submission.client_request_id
            )
            if existing is not None:
                raise _existing_outcome(
                    fingerprint, existing.id, existing.request_fingerprint
                )
            if await active_run_in_conversation(session, conversation_id):
                raise RunAdmissionRefusedError("run_in_progress")
            if await active_runs_of_owner(session, owner) >= self._active_limit(owner):
                raise RunAdmissionRefusedError("run_limit_reached")
            if await last_position(session, conversation_id) != snapshot.last_position:
                raise RunAdmissionRefusedError("conversation_changed")
            await insert_run(
                session,
                NewRun(
                    id=run_id,
                    conversation_id=conversation_id,
                    client_request_id=submission.client_request_id,
                    request_fingerprint=fingerprint,
                    selection_mode=str(selection["mode"]),
                    requested_model_key=selection["model_key"],
                    requested_policy=selection["policy"],
                    prompt_version=CHAT_PROMPT_VERSION,
                    context_through_position=snapshot.last_position,
                    deadline_at=attempt.deadline_at,
                ),
            )
            user_message.append(
                await insert_user_message(
                    session,
                    conversation_id=conversation_id,
                    run_id=run_id,
                    position=snapshot.last_position + 1,
                    content=submission.message,
                )
            )

        try:
            attempt = await self._executor.admit(
                principal, decision, request, run_id=run_id, prelude=prelude
            )
        except AdmissionRefusedError as refused:
            raise RunAdmissionRefusedError(refused.code) from None
        except QuotaExceededError as exceeded:
            raise RunAdmissionRefusedError(
                "quota_exceeded", retry_after=exceeded.retry_after
            ) from None
        except BudgetExceededError as exceeded:
            raise RunAdmissionRefusedError(
                "budget_exceeded", retry_after=exceeded.retry_after
            ) from None
        except IntegrityError as error:
            raise await self._conflict(
                _constraint(error), conversation_id, submission, fingerprint
            ) from None
        return AdmittedRun(
            run_id=run_id,
            conversation_id=conversation_id,
            user_message_id=user_message[0],
            context_through_position=snapshot.last_position,
            prompt_version=CHAT_PROMPT_VERSION,
            decision=decision,
            attempt=attempt,
            request=request,
        )

    async def _conflict(
        self,
        constraint: str | None,
        conversation_id: uuid.UUID,
        submission: RunSubmission,
        fingerprint: bytes,
    ) -> RunAdmissionRefusedError:
        """Map a uniqueness violation after the rollback; idempotency first."""
        async with self._sessions() as session:
            existing = await run_by_key(
                session, conversation_id, submission.client_request_id
            )
        if existing is not None:
            return _existing_outcome(
                fingerprint, existing.id, existing.request_fingerprint
            )
        if constraint == _ACTIVE_RUN_CONSTRAINT:
            return RunAdmissionRefusedError("run_in_progress")
        if constraint == _POSITION_CONSTRAINT:
            return RunAdmissionRefusedError("conversation_changed")
        raise RuntimeError("unexpected integrity violation during admission")
