"""Just-in-time provisioning: verified identity to private principal (Task 2.3.2).

``provision_private_principal`` is the identity module's application use case
for private callers. It accepts only a ``VerifiedIdentity`` (the output of token
verification, never caller-supplied fields) and resolves it by the exact issuer
and subject pair:

1. look the user up; an existing user causes no write;
2. only when absent, insert it with ``add_user_if_absent``, which is safe
   against concurrent first requests (``INSERT ... ON CONFLICT DO NOTHING``);
3. commit, and only then return the principal.

The use case owns one short transaction on a session that has none yet
(Architecture §4.7): the caller provides a fresh session and closes it. No
network call happens inside the transaction. Any failure, including a failed
commit, propagates unchanged and no principal is returned; database errors
reach the API's sanitized database error boundary. Nothing is logged here:
identity values are personal data, and durable security audit records are a
later block (Block 2.6).
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.access_tokens import VerifiedIdentity
from app.modules.identity.infrastructure.users import add_user_if_absent, find_user
from app.modules.identity.principals import PrivatePrincipal


async def provision_private_principal(
    session: AsyncSession, identity: VerifiedIdentity
) -> PrivatePrincipal:
    """Return the principal for a verified identity, creating its user if new."""
    async with session.begin():
        user = await find_user(
            session, issuer=identity.issuer, subject=identity.subject
        )
        if user is None:
            user = await add_user_if_absent(
                session, issuer=identity.issuer, subject=identity.subject
            )
        user_id = user.id
    # Reached only after a successful commit.
    return PrivatePrincipal(user_id=user_id)
