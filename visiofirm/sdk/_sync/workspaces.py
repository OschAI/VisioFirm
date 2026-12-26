# Written by tools/sync_sdk.py from visiofirm/sdk/_async/workspaces.py: edit that file, then run the script again.
"""The workspaces you belong to: members, invitations and logo."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from visiofirm.schemas.organisations import InvitationCreated, InvitationOut, MemberOut, OrganisationOut
from visiofirm.sdk._sync.transport import Transport
from visiofirm.sdk.models import many, one


class WorkspaceCalls(Transport):
    """The workspaces you belong to: your own and each shared one."""

    def orgs(self) -> list[OrganisationOut]:
        """The workspaces you belong to: your personal one and each shared one, with your role."""
        return many(OrganisationOut, self._call("GET", "/orgs"))

    def create_org(self, name: str) -> OrganisationOut:
        """A new workspace, owned by you; its ``slug`` names it everywhere else."""
        return one(OrganisationOut, self._call("POST", "/orgs", json={"name": name}))

    def members(self, org: str) -> list[MemberOut]:
        return many(MemberOut, self._call("GET", "/orgs/{slug}/members", {"slug": org}))

    def set_member(
        self, org: str, username: str, role: Literal["owner", "editor", "viewer"] | None = None
    ) -> MemberOut:
        """Add an existing account to ``org`` (owners only), or change its role.

        Without ``role`` a member keeps theirs, and someone new joins as an editor.
        """
        body = {"username": username, "role": role}
        return one(MemberOut, self._call("PUT", "/orgs/{slug}/members", {"slug": org}, json=body))

    def remove_member(self, org: str, username: str) -> None:
        self._call("DELETE", "/orgs/{slug}/members/{username}", {"slug": org, "username": username})

    def invite(
        self,
        org: str,
        *,
        email: str | None = None,
        role: Literal["owner", "editor", "viewer"] = "editor",
        expires_in_days: int = 7,
    ) -> InvitationCreated:
        """Invite someone into ``org`` (its slug); without ``email``, make a link anyone holding it may use.

        An address that already has an account joins at once (``member``);
        otherwise the answer carries the ``link`` to pass on, shown once.
        """
        body = {"email": email, "role": role, "expires_in_days": expires_in_days}
        return one(
            InvitationCreated, self._call("POST", "/orgs/{slug}/invitations", {"slug": org}, json=body)
        )

    def invitations(self, org: str) -> list[InvitationOut]:
        return many(InvitationOut, self._call("GET", "/orgs/{slug}/invitations", {"slug": org}))

    def cancel_invitation(self, org: str, invitation_id: int) -> None:
        self._call(
            "DELETE",
            "/orgs/{slug}/invitations/{invitation_id}",
            {"slug": org, "invitation_id": invitation_id},
        )

    def org_logo(self, org: str) -> bytes:
        found = self._call("GET", "/orgs/{slug}/logo", {"slug": org})
        return found if isinstance(found, bytes) else b""

    def set_org_logo(
        self, org: str, image: bytes | str | Path, *, filename: str = "logo.png"
    ) -> OrganisationOut:
        """Upload ``org``'s logo (PNG, JPEG or WebP; owners only)."""
        data = image if isinstance(image, bytes) else self._on_disk(Path(image).read_bytes)
        name = filename if isinstance(image, bytes) else Path(image).name
        return one(
            OrganisationOut,
            self._call("PUT", "/orgs/{slug}/logo", {"slug": org}, files=[("file", (name, data))]),
        )

    def delete_org_logo(self, org: str) -> OrganisationOut:
        """Back to the generated emblem."""
        return one(OrganisationOut, self._call("DELETE", "/orgs/{slug}/logo", {"slug": org}))
