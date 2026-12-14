"""Just-in-time provisioning: verified identity to private principal (Task 2.3.2).

``provision_private_principal`` is the identity module's application use case
for private callers. It accepts only a ``VerifiedIdentity`` (the output of token
verification, never caller-supplied fields) and resolves it by the exact issuer
and subject pair:

1. look the user up; an existing user causes no write;
2. only when absent, insert it with ``add_user_if_absent``, which is safe
   against concurrent first requests (``INSERT ... ON CONFLICT DO NOTHING``);
3. when this request inserted the user, write the mandatory ``user.provisioned``
   security audit record in the same transaction (Block 2.6), so a user never
   exists without it; a failed audit insert fails provisioning;
4. commit, and only then return the principal.

The use case owns one short transaction on a session that has none yet
(Architecture §4.7): the caller provides a fresh session and closes it. No
network call happens inside the transaction. Any failure, including a failed
commit, propagates unchanged and no principal is returned; database errors
reach the API's sanitized database error boundary. Nothing is logged here:
identity values are personal data. The audit record holds only the internal
user ID, never the issuer or subject.
"""

from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.telemetry import (
    SecurityEvent,
    SubjectKind,
    record_security_event,
)
from app.modules.identity.access_tokens import VerifiedIdentity
from app.modules.identity.infrastructure.users import add_user_if_absent, find_user
from app.modules.identity.principals import PrivatePrincipal

USER_PROVISIONED_EVENT: Final = "user.provisioned"


async def provision_private_principal(
    session: AsyncSession, identity: VerifiedIdentity
) -> PrivatePrincipal:
    """Return the principal for a verified identity, creating its user if new."""
    async with session.begin():
        user = await find_user(
            session, issuer=identity.issuer, subject=identity.subject
        )
        if user is None:
            user, created = await add_user_if_absent(
                session, issuer=identity.issuer, subject=identity.subject
            )
            if created:
                await record_security_event(
                    session,
                    SecurityEvent(
                        event_type=USER_PROVISIONED_EVENT,
                        reason_code="just_in_time",
                        subject_kind=SubjectKind.PRIVATE_USER,
                        subject_id=user.id,
                    ),
                )
        user_id = user.id
    # Reached only after a successful commit.
    return PrivatePrincipal(user_id=user_id)
