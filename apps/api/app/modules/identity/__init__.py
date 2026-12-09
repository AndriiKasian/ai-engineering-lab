"""Identity module: authentication of callers and private principals.

Public interface (Architecture §4.4). Other modules import only from here:
``CurrentPrincipal`` (endpoint parameter for a private user),
``get_private_principal`` and ``PrivatePrincipal``; ``CurrentIdentity``,
``get_verified_identity`` and ``VerifiedIdentity`` for authentication alone. The
composition root (``app.main_api``) also uses the construction functions,
``IdentityConfigurationError``, the state attribute and the module's router
(``create_identity_router``, Task 2.3.3). Token-validation
internals (policy, verifier, key source, reason codes), provisioning, ORM models
and data access stay private to the module.
"""

from app.modules.identity.access_tokens import VerifiedIdentity
from app.modules.identity.api import create_identity_router
from app.modules.identity.configuration import (
    IdentityConfigurationError,
    create_access_token_verifier,
    create_key_set_http_client,
)
from app.modules.identity.dependencies import (
    VERIFIER_STATE_ATTRIBUTE,
    CurrentIdentity,
    CurrentPrincipal,
    get_private_principal,
    get_verified_identity,
)
from app.modules.identity.principals import PrivatePrincipal

__all__ = [
    "VERIFIER_STATE_ATTRIBUTE",
    "CurrentIdentity",
    "CurrentPrincipal",
    "IdentityConfigurationError",
    "PrivatePrincipal",
    "VerifiedIdentity",
    "create_access_token_verifier",
    "create_identity_router",
    "create_key_set_http_client",
    "get_private_principal",
    "get_verified_identity",
]
