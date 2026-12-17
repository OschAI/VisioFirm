"""Access tokens: personal (fine-grained), service and OAuth.

A token is shown once and stored as its SHA-256. A personal access token can
be narrowed to some projects and to read-only, and given an expiry, as GitHub
and Hugging Face fine-grained tokens are; the MCP setup hands each agent its
own, so one can be revoked without touching the others. Tokens for accounts
that are not a person -- service accounts -- come from a plugin.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, Row, insert, select, update

from visiofirm.actor import current
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import access_token, as_utc
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas import TokenOut

PREFIX = {"pat": "vfp_", "service": "vfs_", "oauth": "vfo_"}
ALL_SCOPES = ("read", "write", "review", "admin")


@dataclass(frozen=True)
class Token:
    id: int
    user_id: int
    kind: str
    name: str
    scopes: tuple[str, ...]
    projects: tuple[str, ...] | None
    client_id: str | None
    expires_at: datetime | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None

    def public(self) -> TokenOut:
        return TokenOut(
            id=self.id,
            kind=self.kind,
            name=self.name,
            scopes=list(self.scopes),
            projects=list(self.projects) if self.projects is not None else None,
            client_id=self.client_id,
            expires_at=self.expires_at,
            created_at=self.created_at,
            last_used_at=self.last_used_at,
            revoked=self.revoked_at is not None,
        )


def hash_secret(raw: str) -> str:
    """What is stored in place of a secret handed out once: its SHA-256, so a leaked table grants nothing."""
    return hashlib.sha256(raw.encode()).hexdigest()


def _row(row: Row) -> Token:
    projects = json.loads(row.projects) if row.projects else None
    return Token(
        row.id,
        row.user_id,
        row.kind,
        row.name,
        tuple(json.loads(row.scopes or "[]")),
        tuple(projects) if projects is not None else None,
        row.client_id,
        as_utc(row.expires_at) if row.expires_at else None,
        as_utc(row.created_at),
        as_utc(row.last_used_at) if row.last_used_at else None,
        as_utc(row.revoked_at) if row.revoked_at else None,
    )


def create(
    user_id: int,
    name: str,
    *,
    kind: str = "pat",
    scopes: list[str] | None = None,
    projects: list[str] | None = None,
    expires_in_days: int | None = None,
    client_id: str | None = None,
) -> tuple[str, Token]:
    if kind not in PREFIX:
        raise ValidationFailed("Unknown token kind", kind=kind)
    scopes = list(scopes or ALL_SCOPES)
    # "refresh" marks an OAuth refresh token: it only buys new access tokens,
    # and the authorisation plugin refuses it on API calls.
    known = set(ALL_SCOPES) | ({"refresh"} if kind == "oauth" else set())
    unknown = set(scopes) - known
    if unknown:
        raise ValidationFailed("Unknown scopes", scopes=sorted(unknown))
    raw = PREFIX[kind] + secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=expires_in_days) if expires_in_days else None
    with transaction() as conn:
        token_id = conn.execute(
            insert(access_token).values(
                user_id=user_id,
                kind=kind,
                name=name.strip()[:120] or kind,
                token_hash=hash_secret(raw),
                scopes=json.dumps(scopes),
                projects=json.dumps(projects) if projects is not None else None,
                client_id=client_id,
                expires_at=expires,
            )
        ).inserted_primary_key[0]
    return raw, get(token_id)


def get(token_id: int) -> Token:
    with connection() as conn:
        row = conn.execute(select(access_token).where(access_token.c.id == token_id)).first()
    if row is None:
        raise NotFound("No such token", token=token_id)
    return _row(row)


def verify(raw: str) -> Token | None:
    """The live token for ``raw``, or None (unknown, revoked or expired)."""
    if not raw or not raw.startswith(tuple(PREFIX.values())):
        return None
    with transaction() as conn:
        row = conn.execute(select(access_token).where(access_token.c.token_hash == hash_secret(raw))).first()
        if row is None:
            return None
        found = _row(row)
        now = datetime.now(UTC)
        if found.revoked_at is not None or (found.expires_at is not None and found.expires_at <= now):
            return None
        if found.last_used_at is None or (now - found.last_used_at).total_seconds() > 60:
            conn.execute(update(access_token).where(access_token.c.id == found.id).values(last_used_at=now))
    return found


def _told_of(token: Token) -> bool:
    """Whether the caller may know of it: a token limited to some projects knows of none that reach further."""
    reach = current().projects
    return reach is None or (token.projects is not None and reach.issuperset(token.projects))


def of_user(user_id: int, kind: str | None = None) -> list[Token]:
    query = select(access_token).where(access_token.c.user_id == user_id).order_by(access_token.c.id.desc())
    if kind:
        query = query.where(access_token.c.kind == kind)
    with connection() as conn:
        return [token for token in map(_row, conn.execute(query)) if _told_of(token)]


def forget_project_conn(conn: Connection, folder: str) -> None:
    """Take a deleted project out of the tokens limited to it, so that none opens a later one of its name.

    A token limited to that project alone keeps an empty limit, which opens nothing.
    """
    limited = conn.execute(
        select(access_token.c.id, access_token.c.projects).where(access_token.c.projects.is_not(None))
    ).all()
    for token_id, projects in limited:
        folders = json.loads(projects)
        if folder in folders:
            left = [name for name in folders if name != folder]
            conn.execute(
                update(access_token).where(access_token.c.id == token_id).values(projects=json.dumps(left))
            )


def revoke(token_id: int, user_id: int | None = None) -> Token:
    found = get(token_id)
    if user_id is not None and (found.user_id != user_id or not _told_of(found)):
        raise NotFound("No such token", token=token_id)
    with transaction() as conn:
        conn.execute(
            update(access_token).where(access_token.c.id == token_id).values(revoked_at=datetime.now(UTC))
        )
    return get(token_id)
