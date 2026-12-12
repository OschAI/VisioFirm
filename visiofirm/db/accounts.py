"""Accounts, organisations and project ownership.

Projects belong to an organisation rather than to a user, because annotation is
collaborative: review workflows, shared class lists and hand-offs all assume
more than one person can reach the same data. A single-user install never meets
the concept -- signing in creates a personal organisation and everything lands
in it -- while a shared install invites people into one.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import membership, organisation, project, users
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.passwords import hash_password


class Role(StrEnum):
    """What a member may do with the organisation's projects."""

    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"

    @property
    def can_read(self) -> bool:
        return True

    @property
    def can_write(self) -> bool:
        return self in (Role.OWNER, Role.EDITOR)

    @property
    def can_administer(self) -> bool:
        return self is Role.OWNER


@dataclass(frozen=True, slots=True)
class Organisation:
    org_id: int
    name: str
    slug: str
    personal: bool


@dataclass(frozen=True, slots=True)
class Member:
    user_id: int
    username: str
    email: str
    role: Role


@dataclass(frozen=True, slots=True)
class Account:
    """One row of ``users``, including the password hash.

    The hash is here because sign-in needs it; :class:`visiofirm.models.user.User`
    is the narrower shape everything else receives.
    """

    id: int
    username: str
    email: str
    password_hash: str
    first_name: str
    last_name: str
    company: str
    api_key: str | None
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class UserUpdate:
    """The fields a profile edit may change. ``None`` means "leave alone"."""

    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    company: str | None = None
    password: str | None = None


@dataclass(frozen=True, slots=True)
class ProjectRecord:
    """Which organisation owns a project folder."""

    name: str
    org_id: int
    created_by: int | None


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if not slug:
        raise ValidationFailed("Organisation name must contain a letter or digit", name=value[:80])
    return slug[:64]


def _organisation(row: RowMapping) -> Organisation:
    return Organisation(row["id"], row["name"], row["slug"], bool(row["personal"]))


def _account(row: RowMapping) -> Account:
    return Account(
        id=row["id"],
        username=row["username"],
        email=row["email"],
        password_hash=row["password_hash"],
        first_name=row["first_name"],
        last_name=row["last_name"],
        company=row["company"] or "",
        api_key=row["api_key"],
        created_at=row["created_at"],
    )


class AccountStore:
    """Reads and writes for accounts, organisations and project ownership."""

    # ----------------------------------------------------------- organisations
    def create_organisation(self, name: str, *, owner_id: int, personal: bool = False) -> Organisation:
        slug = slugify(name)
        with transaction() as conn:
            if conn.execute(select(organisation.c.id).where(organisation.c.slug == slug)).first():
                raise Conflict("An organisation with that name already exists", slug=slug)
            org_id = conn.execute(
                insert(organisation).values(name=name, slug=slug, personal=personal)
            ).inserted_primary_key[0]
            conn.execute(insert(membership).values(org_id=org_id, user_id=owner_id, role=str(Role.OWNER)))
        return Organisation(org_id, name, slug, personal)

    def personal_organisation(self, user_id: int, username: str) -> Organisation:
        """The organisation a user's own projects go to, created on first use."""
        with connection() as conn:
            row = (
                conn.execute(
                    select(organisation)
                    .select_from(organisation.join(membership, membership.c.org_id == organisation.c.id))
                    .where(membership.c.user_id == user_id, organisation.c.personal.is_(True))
                    .limit(1)
                )
                .mappings()
                .first()
            )
        if row is not None:
            return _organisation(row)

        name = f"{username}'s workspace"
        base = slugify(username)
        for attempt in range(100):
            try:
                suffix = "" if attempt == 0 else f"-{attempt}"
                return self._create_personal(name, f"{base}{suffix}"[:64], user_id)
            except Conflict:
                continue
        raise Conflict("Could not allocate a personal organisation", user_id=user_id)

    def _create_personal(self, name: str, slug: str, user_id: int) -> Organisation:
        with transaction() as conn:
            if conn.execute(select(organisation.c.id).where(organisation.c.slug == slug)).first():
                raise Conflict("slug taken", slug=slug)
            org_id = conn.execute(
                insert(organisation).values(name=name, slug=slug, personal=True)
            ).inserted_primary_key[0]
            conn.execute(insert(membership).values(org_id=org_id, user_id=user_id, role=str(Role.OWNER)))
        return Organisation(org_id, name, slug, True)

    def organisation(self, org_id: int) -> Organisation:
        with connection() as conn:
            row = conn.execute(select(organisation).where(organisation.c.id == org_id)).mappings().first()
        if row is None:
            raise NotFound("Organisation not found", org_id=org_id)
        return _organisation(row)

    def organisation_by_slug(self, slug: str) -> Organisation:
        with connection() as conn:
            row = conn.execute(select(organisation).where(organisation.c.slug == slug)).mappings().first()
        if row is None:
            raise NotFound("Organisation not found", org=slug)
        return _organisation(row)

    def organisations_for(self, user_id: int) -> list[tuple[Organisation, Role]]:
        with connection() as conn:
            rows = (
                conn.execute(
                    select(organisation, membership.c.role)
                    .select_from(organisation.join(membership, membership.c.org_id == organisation.c.id))
                    .where(membership.c.user_id == user_id)
                    .order_by(organisation.c.id)
                )
                .mappings()
                .all()
            )
        return [(_organisation(r), Role(r["role"])) for r in rows]

    def members(self, org_id: int) -> list[Member]:
        with connection() as conn:
            rows = (
                conn.execute(
                    select(users.c.id, users.c.username, users.c.email, membership.c.role)
                    .select_from(membership.join(users, users.c.id == membership.c.user_id))
                    .where(membership.c.org_id == org_id)
                    .order_by(users.c.id)
                )
                .mappings()
                .all()
            )
        return [Member(r["id"], r["username"], r["email"], Role(r["role"])) for r in rows]

    def add_member(self, org_id: int, user_id: int, role: Role) -> None:
        with transaction() as conn:
            existing = conn.execute(
                select(membership.c.role).where(
                    membership.c.org_id == org_id, membership.c.user_id == user_id
                )
            ).first()
            if existing is None:
                conn.execute(insert(membership).values(org_id=org_id, user_id=user_id, role=str(role)))
            else:
                conn.execute(
                    update(membership)
                    .where(membership.c.org_id == org_id, membership.c.user_id == user_id)
                    .values(role=str(role))
                )

    def remove_member(self, org_id: int, user_id: int) -> None:
        with transaction() as conn:
            role = conn.execute(
                select(membership.c.role).where(
                    membership.c.org_id == org_id, membership.c.user_id == user_id
                )
            ).scalar_one_or_none()
            if role is None:
                raise NotFound("Not a member of this organisation", user_id=user_id)
            owners = conn.execute(
                select(func.count())
                .select_from(membership)
                .where(membership.c.org_id == org_id, membership.c.role == str(Role.OWNER))
            ).scalar_one()
            if role == str(Role.OWNER) and owners <= 1:
                raise Conflict("An organisation must keep at least one owner", org_id=org_id)
            conn.execute(
                delete(membership).where(membership.c.org_id == org_id, membership.c.user_id == user_id)
            )

    def role_in(self, org_id: int, user_id: int) -> Role | None:
        with connection() as conn:
            role = conn.execute(
                select(membership.c.role).where(
                    membership.c.org_id == org_id, membership.c.user_id == user_id
                )
            ).scalar_one_or_none()
        return Role(role) if role else None

    # ------------------------------------------------------------------ projects
    def project_record(self, folder: str) -> ProjectRecord | None:
        with connection() as conn:
            row = (
                conn.execute(
                    select(project.c.folder, project.c.org_id, project.c.created_by).where(
                        project.c.folder == folder
                    )
                )
                .mappings()
                .first()
            )
        return ProjectRecord(row["folder"], row["org_id"], row["created_by"]) if row else None

    def projects_visible_to(self, user_id: int) -> list[ProjectRecord]:
        with connection() as conn:
            rows = (
                conn.execute(
                    select(project.c.folder, project.c.org_id, project.c.created_by)
                    .select_from(project.join(membership, membership.c.org_id == project.c.org_id))
                    .where(membership.c.user_id == user_id)
                    .order_by(project.c.folder)
                )
                .mappings()
                .all()
            )
        return [ProjectRecord(r["folder"], r["org_id"], r["created_by"]) for r in rows]

    def authorise(self, folder: str, user_id: int, *, write: bool = False) -> ProjectRecord:
        """Return the project only if this user may use it."""
        record = self.project_record(folder)
        if record is None:
            raise NotFound("Project not found", project=folder)
        role = self.role_in(record.org_id, user_id)
        if role is None:
            # Deliberately indistinguishable from "no such project": a stranger
            # should not be able to enumerate project names by status code.
            raise NotFound("Project not found", project=folder)
        if write and not role.can_write:
            raise AuthorizationFailed("Your role does not allow changes here", role=str(role))
        return record

    # --------------------------------------------------------------------- users
    def create_user(
        self,
        *,
        first_name: str,
        last_name: str,
        username: str,
        email: str,
        password: str,
        company: str = "",
    ) -> int | None:
        """Register an account, returning its id or ``None`` if it is taken."""
        with transaction() as conn:
            taken = conn.execute(
                select(users.c.id).where((users.c.username == username) | (users.c.email == email))
            ).first()
            if taken is not None:
                return None
            return conn.execute(
                insert(users).values(
                    first_name=first_name,
                    last_name=last_name,
                    username=username,
                    email=email,
                    password_hash=hash_password(password),
                    company=company or "",
                )
            ).inserted_primary_key[0]

    def _account(self, column, value: object) -> Account | None:
        with connection() as conn:
            row = conn.execute(select(users).where(column == value)).mappings().first()
        return _account(row) if row else None

    def by_id(self, user_id: int) -> Account | None:
        return self._account(users.c.id, user_id)

    def by_username(self, username: str) -> Account | None:
        return self._account(users.c.username, username)

    def by_email(self, email: str) -> Account | None:
        return self._account(users.c.email, email)

    def by_api_key(self, api_key: str) -> Account | None:
        return self._account(users.c.api_key, api_key)

    def users(self) -> list[Account]:
        with connection() as conn:
            rows = conn.execute(select(users).order_by(users.c.id)).mappings().all()
        return [_account(row) for row in rows]

    def update_user(self, user_id: int, changes: UserUpdate) -> bool:
        """Apply a profile edit. Unset fields are left alone."""
        values: dict[str, str] = {
            field: value
            for field in ("first_name", "last_name", "email", "company")
            if (value := getattr(changes, field)) is not None
        }
        if changes.password is not None:
            values["password_hash"] = hash_password(changes.password)
        if not values:
            return False
        with transaction() as conn:
            result = conn.execute(update(users).where(users.c.id == user_id).values(**values))
            return result.rowcount > 0

    def rotate_api_key(self, user_id: int) -> str:
        key = secrets.token_urlsafe(32)
        with transaction() as conn:
            conn.execute(update(users).where(users.c.id == user_id).values(api_key=key))
        return key


_store = AccountStore()


def get_account_store() -> AccountStore:
    """The process-wide store. Stateless: the engine carries the connection."""
    return _store
