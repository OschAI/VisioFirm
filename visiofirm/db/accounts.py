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
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from itertools import chain, count
from typing import Literal

from sqlalchemy import Connection, and_, delete, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement

from visiofirm.actor import current
from visiofirm.db.engine import among, atomic, connection, insert_ignore, transaction
from visiofirm.db.tables import _now, membership, organisation, project, users
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.passwords import hash_password
from visiofirm.tokens import hash_secret


class Role(StrEnum):
    """What a member may do with the organisation's projects."""

    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"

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
    disabled: bool = False


@dataclass(frozen=True, slots=True)
class UserUpdate:
    """The fields a profile edit may change. ``None`` means "leave alone"."""

    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    company: str | None = None
    password: str | None = None


Visibility = Literal["organisation", "private"]


@dataclass(frozen=True, slots=True)
class ProjectRecord:
    """Which organisation owns a project folder, and who in it may see it."""

    name: str
    org_id: int
    created_by: int | None
    visibility: Visibility = "organisation"
    archived: bool = False


@dataclass(frozen=True, slots=True)
class RecentProject:
    folder: str
    title: str


def slugify(value: str) -> str:
    """The slug a name starts from; one already in use gets a number (see ``_add_organisation``)."""
    if not any(char.isalnum() for char in value):
        raise ValidationFailed("Organisation name must contain a letter or digit", name=value[:80])
    # A name in a script the slug drops entirely still needs one.
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")[:64] or "organisation"


def _same_name(one: str, other: str) -> bool:
    return one.strip().casefold() == other.strip().casefold()


def _organisation(row: RowMapping) -> Organisation:
    return Organisation(row["id"], row["name"], row["slug"], bool(row["personal"]))


def _personal_of(conn: Connection, user_id: int) -> Organisation | None:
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
    return None if row is None else _organisation(row)


def _record(row: RowMapping) -> ProjectRecord:
    return ProjectRecord(
        name=row["folder"],
        org_id=row["org_id"],
        created_by=row["created_by"],
        visibility="private" if row["visibility"] == "private" else "organisation",
        archived=row["archived_at"] is not None,
    )


_RECORD_COLUMNS = (
    project.c.folder,
    project.c.org_id,
    project.c.created_by,
    project.c.visibility,
    project.c.archived_at,
)


def _visible_to(user_id: int) -> ColumnElement[bool]:
    """A project row this member may see: any but another member's private project.

    A token limited to some projects sees those alone.
    """
    shared = or_(
        project.c.visibility != "private",
        project.c.created_by == user_id,
        membership.c.role == str(Role.OWNER),
    )
    reach = current().projects
    return shared if reach is None else and_(shared, project.c.folder.in_(sorted(reach)))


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
        disabled=row["disabled_at"] is not None,
    )


class AccountStore:
    """Reads and writes for accounts, organisations and project ownership."""

    # ----------------------------------------------------------- organisations
    def create_organisation(self, name: str, *, owner_id: int) -> Organisation:
        """A shared organisation. Its name is its own, whatever the case; its slug is the first free one."""
        return self._add_organisation(name, slugify(name), owner_id, personal=False)

    def personal_organisation(self, user_id: int, username: str) -> Organisation:
        """The organisation a user's own projects go to, created on first use."""
        with connection() as conn:
            found = _personal_of(conn, user_id)
        if found is not None:
            return found
        name = f"{username}'s workspace"
        return self._add_organisation(name, slugify(username), user_id, personal=True)

    def _add_organisation(self, name: str, base: str, owner_id: int, *, personal: bool) -> Organisation:
        """Store an organisation under the first free slug made from ``base``."""
        # Again when a request at the same moment takes the slug between the look and the insert.
        for _ in range(10):
            with transaction() as conn:
                # Compared here: SQLite's lower() only knows ASCII.
                rows = conn.execute(
                    select(organisation.c.name, organisation.c.slug, organisation.c.personal)
                ).all()
                # After the slugs: a workspace whose slug they show as taken is then seen here too.
                if personal and (made := _personal_of(conn, owner_id)):
                    return made
                if not personal and any(not row.personal and _same_name(row.name, name) for row in rows):
                    raise Conflict("An organisation with that name already exists", name=name)
                taken = {row.slug for row in rows}
                ends = chain([""], (f"-{n}" for n in count(1)))
                slug = next(s for end in ends if (s := base[: 64 - len(end)] + end) not in taken)
                org_id = conn.execute(
                    insert_ignore(conn, organisation)
                    .values(name=name, slug=slug, personal=personal)
                    .returning(organisation.c.id)
                ).scalar_one_or_none()
                if org_id is not None:
                    conn.execute(
                        insert(membership).values(org_id=org_id, user_id=owner_id, role=str(Role.OWNER))
                    )
                    return Organisation(org_id, name, slug, personal)
        raise Conflict("Could not store the organisation: try again", name=name)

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
        """The organisations someone belongs to; through a token limited to some projects, only theirs."""
        mine = (
            select(organisation, membership.c.role)
            .select_from(organisation.join(membership, membership.c.org_id == organisation.c.id))
            .where(membership.c.user_id == user_id)
            .order_by(organisation.c.id)
        )
        reach = current().projects
        if reach is not None:
            mine = mine.where(
                organisation.c.id.in_(select(project.c.org_id).where(project.c.folder.in_(sorted(reach))))
            )
        with connection() as conn:
            rows = conn.execute(mine).mappings().all()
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

    def member_counts(self, org_ids: list[int]) -> dict[int, int]:
        """How many members each of ``org_ids`` has, in one query."""
        with connection() as conn:
            rows = conn.execute(
                select(membership.c.org_id, func.count())
                .where(membership.c.org_id.in_(org_ids))
                .group_by(membership.c.org_id)
            ).all()
        return {org_id: count for org_id, count in rows}

    @staticmethod
    def _check_change(conn: Connection, org_id: int, user_id: int, role: Role | None) -> Role | None:
        """Refuse what may not happen to a member (``role`` None removes them); answers their role now."""
        of_org = membership.c.org_id == org_id
        # Every owner's row is locked, in one order: two owners who remove or
        # demote each other at the same moment must not both succeed.
        owners = (
            conn.execute(
                select(membership.c.user_id)
                .where(of_org, membership.c.role == str(Role.OWNER))
                .order_by(membership.c.user_id)
                .with_for_update()
            )
            .scalars()
            .all()
        )
        now = conn.execute(
            select(membership.c.role).where(of_org, membership.c.user_id == user_id)
        ).scalar_one_or_none()
        if now is None and role is None:
            raise NotFound("Not a member of this organisation", user_id=user_id)
        if now == str(Role.OWNER) and role is not Role.OWNER and len(owners) <= 1:
            # Nobody could manage the organisation again.
            raise Conflict("An organisation must keep at least one owner", org_id=org_id)
        return Role(now) if now else None

    def check_change(self, org_id: int, user_id: int, role: Role | None) -> Role | None:
        """What :meth:`add_member` (or with None :meth:`remove_member`) would refuse, changing nothing."""
        with transaction() as conn:
            return self._check_change(conn, org_id, user_id, role)

    def add_member(self, org_id: int, user_id: int, role: Role) -> None:
        with atomic(), transaction() as conn:
            if self._check_change(conn, org_id, user_id, role) is None:
                conn.execute(insert(membership).values(org_id=org_id, user_id=user_id, role=str(role)))
            else:
                conn.execute(
                    update(membership)
                    .where(membership.c.org_id == org_id, membership.c.user_id == user_id)
                    .values(role=str(role))
                )

    def remove_member(self, org_id: int, user_id: int) -> None:
        with atomic(), transaction() as conn:
            self._check_change(conn, org_id, user_id, None)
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
            row = conn.execute(select(*_RECORD_COLUMNS).where(project.c.folder == folder)).mappings().first()
        return _record(row) if row else None

    def projects_visible_to(self, user_id: int) -> list[ProjectRecord]:
        with connection() as conn:
            rows = (
                conn.execute(
                    select(*_RECORD_COLUMNS)
                    .select_from(project.join(membership, membership.c.org_id == project.c.org_id))
                    .where(membership.c.user_id == user_id, _visible_to(user_id))
                    .order_by(project.c.folder)
                )
                .mappings()
                .all()
            )
        return [_record(r) for r in rows]

    def recent_projects(self, user_id: int, limit: int) -> list[RecentProject]:
        """The newest projects this account may open, archived ones left out."""
        with connection() as conn:
            rows = conn.execute(
                select(project.c.folder, project.c.name)
                .select_from(project.join(membership, membership.c.org_id == project.c.org_id))
                .where(membership.c.user_id == user_id, _visible_to(user_id), project.c.archived_at.is_(None))
                .order_by(project.c.created_at.desc(), project.c.id.desc())
                .limit(limit)
            ).all()
        return [RecentProject(folder, title) for folder, title in rows]

    def authorise(self, folder: str, user_id: int, *, write: bool = False) -> ProjectRecord:
        """Return the project only if this user may use it."""
        record = self.project_record(folder)
        if record is None:
            raise NotFound("Project not found", project=folder)
        role = self.role_in(record.org_id, user_id)
        hidden = record.visibility == "private" and role is not Role.OWNER and record.created_by != user_id
        if role is None or hidden:
            # Deliberately indistinguishable from "no such project": a stranger
            # should not be able to enumerate project names by status code.
            raise NotFound("Project not found", project=folder)
        if write and not role.can_write:
            raise AuthorizationFailed("Your role does not allow changes here", role=str(role))
        return record

    def set_visibility(self, folder: str, visibility: Visibility) -> None:
        self._update_project(folder, visibility=visibility)

    def set_archived(self, folder: str, archived: bool) -> None:
        self._update_project(folder, archived_at=datetime.now(UTC) if archived else None)

    def transfer_project(self, folder: str, org_id: int) -> None:
        """Hand a project to another organisation; its members' roles there apply from now on."""
        self._update_project(folder, org_id=org_id)

    def _update_project(self, folder: str, **values: object) -> None:
        with transaction() as conn:
            conn.execute(update(project).where(project.c.folder == folder).values(**values))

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

    def by_ids(self, user_ids: Collection[int]) -> list[Account]:
        if not user_ids:
            return []
        with connection() as conn:
            rows = conn.execute(select(users).where(among(users.c.id, user_ids))).mappings().all()
        return [_account(row) for row in rows]

    def by_username(self, username: str) -> Account | None:
        return self._account(users.c.username, username)

    def by_email(self, email: str) -> Account | None:
        return self._account(users.c.email, email)

    def by_api_key(self, api_key: str) -> Account | None:
        return self._account(users.c.api_key, hash_secret(api_key))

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
        """A new key, returned once: only its hash is stored.

        Prefixed like access tokens: a bare token_urlsafe starts with "-" one
        time in 64, and ``visiofirm login --token`` then read it as an option.
        Keys issued before keep working; the hash covers the whole key.
        """
        key = "vfk_" + secrets.token_urlsafe(32)
        with transaction() as conn:
            conn.execute(update(users).where(users.c.id == user_id).values(api_key=hash_secret(key)))
        return key

    def set_disabled(self, user_id: int, disabled: bool) -> None:
        """Stop an account signing in and using its tokens, or let it again."""
        with transaction() as conn:
            conn.execute(
                update(users).where(users.c.id == user_id).values(disabled_at=_now() if disabled else None)
            )

    def set_password_hash(self, user_id: int, password_hash: str) -> None:
        """Store an already computed hash (an argon2id upgrade at sign-in)."""
        with transaction() as conn:
            conn.execute(update(users).where(users.c.id == user_id).values(password_hash=password_hash))


_store = AccountStore()


def get_account_store() -> AccountStore:
    """The process-wide store. Stateless: the engine carries the connection."""
    return _store
