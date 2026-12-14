"""Application principals (Architecture §6.2, ADR-0008).

A principal is the application's own representation of the caller, used for
authorization. It is not a token and not a stored user: it holds no claims, no
credentials, no ORM entity and no session, and it does not depend on the
identity provider.

``PrivatePrincipal`` is a user of the private workspace, resolved from a
verified access token. Its only field is the internal user ID, the stable owner
identity of private resources.

``DemoPrincipal`` (Block 2.5) is an anonymous visitor of the public demo,
resolved from a server-issued demo session. It holds the session's internal ID
and expiry, never the token. The two types are unrelated: neither is a subtype
of the other, an endpoint names the one it accepts, and neither is ever
converted into the other.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class PrivatePrincipal:
    """An authenticated private user, identified by the internal user ID."""

    user_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class DemoPrincipal:
    """An anonymous public demo visitor, identified by the demo session ID."""

    session_id: uuid.UUID
    expires_at: datetime
