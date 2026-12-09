"""Identity module: authentication of callers and, in later blocks, principals.

Public interface (Architecture §4.4). Other modules import only from here:
``CurrentIdentity`` (endpoint parameter), ``get_verified_identity`` and
``VerifiedIdentity``. The composition root (``app.main_api``) also uses the
construction functions, ``IdentityConfigurationError`` and the state attribute.
Token-validation internals (policy, verifier, key source, reason codes) stay
private to the module.
"""

from app.modules.identity.access_tokens import VerifiedIdentity
from app.modules.identity.configuration import (
    IdentityConfigurationError,
    create_access_token_verifier,
    create_key_set_http_client,
)
from app.modules.identity.dependencies import (
    VERIFIER_STATE_ATTRIBUTE,
    CurrentIdentity,
    get_verified_identity,
)

__all__ = [
    "VERIFIER_STATE_ATTRIBUTE",
    "CurrentIdentity",
    "IdentityConfigurationError",
    "VerifiedIdentity",
    "create_access_token_verifier",
    "create_key_set_http_client",
    "get_verified_identity",
]
