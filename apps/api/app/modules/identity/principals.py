"""Application principals (Architecture §6.2, ADR-0008).

A principal is the application's own representation of the caller, used for
authorization. It is not a token and not a stored user: it holds no claims, no
credentials, no ORM entity and no session, and it does not depend on the
identity provider.

``PrivatePrincipal`` is a user of the private workspace, resolved from a
verified access token. Its only field is the internal user ID, the stable owner
identity of private resources. Public demo access will have its own, separate
principal type (Block 2.5); the two are never interchangeable.
"""

import uuid
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PrivatePrincipal:
    """An authenticated private user, identified by the internal user ID."""

    user_id: uuid.UUID
