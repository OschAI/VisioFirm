"""Invitations into an organisation, for people who may not have an account yet.

An existing account is added straight away, as before; an invitation is for
everyone else. It is either addressed to one email -- the account signed up
with that address joins -- or a link that whoever holds it may use until it
expires. The app sends no email: the owner copies the link and passes it on.
Only the token's SHA-256 is stored, as for access tokens.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Row, Select, insert, select, update

from visiofirm import events
from visiofirm.db.accounts import Organisation, Role, get_account_store
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import _now, as_utc, invitation, organisation
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.tokens import hash_secret

DEFAULT_DAYS = 7
MAX_DAYS = 90


@dataclass(frozen=True, slots=True)
class Invitation:
    id: int
    org: Organisation
    email: str | None
    role: Role
    created_at: datetime
    expires_at: datetime
    created_by: int


def _invitation(row: Row) -> Invitation:
    org = Organisation(row.org_id, row.name, row.slug, row.personal)
    return Invitation(
        row.id, org, row.email, Role(row.role), as_utc(row.created_at), as_utc(row.expires_at), row.created_by
    )


def _pending() -> Select:
    return (
        select(invitation, organisation.c.name, organisation.c.slug, organisation.c.personal)
        .select_from(invitation.join(organisation, organisation.c.id == invitation.c.org_id))
        .where(
            invitation.c.accepted_at.is_(None),
            invitation.c.cancelled_at.is_(None),
            invitation.c.expires_at > _now(),
        )
    )


def create(
    org: Organisation, role: Role, *, created_by: int, email: str | None = None, days: int = DEFAULT_DAYS
) -> tuple[str, Invitation]:
    """A new invitation and its token, which is shown once and makes the link."""
    if org.personal:
        raise ValidationFailed("A personal workspace has exactly one member", org=org.slug)
    if not 1 <= days <= MAX_DAYS:
        raise ValidationFailed(f"An invitation lasts 1 to {MAX_DAYS} days", days=days)
    raw = secrets.token_urlsafe(24)
    address = email.strip().lower() if email else None
    with transaction() as conn:
        invitation_id = conn.execute(
            insert(invitation).values(
                org_id=org.org_id,
                email=address,
                role=str(role),
                token_hash=hash_secret(raw),
                created_by=created_by,
                created_at=_now(),
                expires_at=datetime.now(UTC) + timedelta(days=days),
            )
        ).inserted_primary_key[0]
    events.emit(
        "invitation.created",
        org_id=org.org_id,
        target=address or "link",
        role=str(role),
        days=days,
        invitation_id=invitation_id,
    )
    return raw, get(invitation_id)


def get(invitation_id: int) -> Invitation:
    with connection() as conn:
        row = conn.execute(_pending().where(invitation.c.id == invitation_id)).first()
    if row is None:
        raise NotFound("No such pending invitation", invitation_id=invitation_id)
    return _invitation(row)


def pending(org_id: int) -> list[Invitation]:
    with connection() as conn:
        rows = conn.execute(
            _pending().where(invitation.c.org_id == org_id).order_by(invitation.c.id.desc())
        ).all()
    return [_invitation(row) for row in rows]


def find(raw: str) -> Invitation:
    """The pending invitation a link's token names; used, cancelled or expired ones are refused alike."""
    with connection() as conn:
        row = conn.execute(_pending().where(invitation.c.token_hash == hash_secret(raw))).first()
    if row is None:
        raise NotFound("This invitation is no longer valid; ask for a new one")
    return _invitation(row)


def cancel(org_id: int, invitation_id: int) -> None:
    with transaction() as conn:
        cancelled = conn.execute(
            update(invitation)
            .where(
                invitation.c.id == invitation_id,
                invitation.c.org_id == org_id,
                invitation.c.accepted_at.is_(None),
                invitation.c.cancelled_at.is_(None),
            )
            .values(cancelled_at=_now())
        ).rowcount
    if not cancelled:
        raise NotFound("No such pending invitation", invitation_id=invitation_id)
    events.emit("invitation.cancelled", org_id=org_id, target=str(invitation_id))


def accept(raw: str, *, user_id: int, email: str) -> Invitation:
    """Add the account to the organisation. An emailed invitation is for that address only.

    A link stays usable until it expires, so a team can share one; an emailed
    invitation is spent by its one use.
    """
    found = find(raw)
    if found.email is not None and found.email != email.strip().lower():
        raise ValidationFailed("This invitation is for another email address")
    store = get_account_store()
    if store.role_in(found.org.org_id, user_id) is None:
        store.add_member(found.org.org_id, user_id, found.role)
    if found.email is not None:
        with transaction() as conn:
            conn.execute(
                update(invitation)
                .where(invitation.c.id == found.id)
                .values(accepted_at=_now(), accepted_by=user_id)
            )
    events.emit(
        "invitation.accepted",
        org_id=found.org.org_id,
        target=str(user_id),
        role=str(found.role),
        invitation_id=found.id,
    )
    return found
