"""Identity module: authentication of callers, private and demo principals.

Public interface (Architecture §4.4). Other modules import only from here:
``CurrentPrincipal``, ``get_private_principal`` and ``PrivatePrincipal`` for a
private user; ``CurrentDemoPrincipal``, ``get_demo_principal`` and
``DemoPrincipal`` for a public demo visitor (Block 2.5); ``CurrentIdentity``,
``get_verified_identity`` and ``VerifiedIdentity`` for authentication alone;
the quota contract (Block 2.6) — ``PrivateQuotaPolicy``, ``DemoQuotaPolicy``,
``QuotaLimit``, ``consume_private_quota``, ``consume_demo_quota``,
``QuotaExceededError`` and ``record_quota_rejection`` — for later admission of
costly operations (Stage 3), with ``SessionLifetimeLimit`` for demo limits
anchored at the session's creation (Block 3.6); the budget ledger contract
(Block 3.6; ADR-0009 D1) — ``BudgetLimits``, ``BudgetScope``,
``BudgetExceededError``, ``SettlementBasis``, ``SettlementResult``,
``reserve_budget``, ``settle_reservation``, ``release_reservation``,
``recover_reservation``, ``remaining_budget`` and ``record_budget_rejection``.
The
composition root (``app.main_api``) also uses the construction functions,
``IdentityConfigurationError``, the state attribute and the module's router
(``create_identity_router``, Task 2.3.3). Token-validation internals (policy,
verifier, key source, reason codes), provisioning, demo session handling, quota
internals (scopes, counters, issuance), ORM models and data access stay private
to the module.
"""

from app.modules.identity.access_tokens import VerifiedIdentity
from app.modules.identity.api import create_identity_router
from app.modules.identity.budgets import (
    BudgetExceededError,
    BudgetLimits,
    BudgetScope,
    SettlementBasis,
    SettlementResult,
    record_budget_rejection,
    recover_reservation,
    release_reservation,
    remaining_budget,
    reserve_budget,
    settle_reservation,
)
from app.modules.identity.configuration import (
    IdentityConfigurationError,
    create_access_token_verifier,
    create_key_set_http_client,
)
from app.modules.identity.dependencies import (
    VERIFIER_STATE_ATTRIBUTE,
    CurrentChatPrincipal,
    CurrentDemoPrincipal,
    CurrentIdentity,
    CurrentPrincipal,
    get_demo_principal,
    get_private_principal,
    get_verified_identity,
)
from app.modules.identity.principals import DemoPrincipal, PrivatePrincipal
from app.modules.identity.quotas import (
    DemoQuotaPolicy,
    PrivateQuotaPolicy,
    QuotaExceededError,
    QuotaLimit,
    SessionLifetimeLimit,
    consume_demo_quota,
    consume_private_quota,
    record_quota_rejection,
)

__all__ = [
    "VERIFIER_STATE_ATTRIBUTE",
    "BudgetExceededError",
    "BudgetLimits",
    "BudgetScope",
    "CurrentChatPrincipal",
    "CurrentDemoPrincipal",
    "CurrentIdentity",
    "CurrentPrincipal",
    "DemoPrincipal",
    "DemoQuotaPolicy",
    "IdentityConfigurationError",
    "PrivatePrincipal",
    "PrivateQuotaPolicy",
    "QuotaExceededError",
    "QuotaLimit",
    "SessionLifetimeLimit",
    "SettlementBasis",
    "SettlementResult",
    "VerifiedIdentity",
    "consume_demo_quota",
    "consume_private_quota",
    "create_access_token_verifier",
    "create_identity_router",
    "create_key_set_http_client",
    "get_demo_principal",
    "get_private_principal",
    "get_verified_identity",
    "record_budget_rejection",
    "record_quota_rejection",
    "recover_reservation",
    "release_reservation",
    "remaining_budget",
    "reserve_budget",
    "settle_reservation",
]
