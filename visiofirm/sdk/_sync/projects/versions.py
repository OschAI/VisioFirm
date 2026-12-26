# Written by tools/sync_sdk.py from visiofirm/sdk/_async/projects/versions.py: edit that file, then run the script again.
"""A project's dataset versions: commits, tags and what changed between them."""

from __future__ import annotations

from typing import Literal

from visiofirm.schemas.base import Deleted
from visiofirm.schemas.versions import CommitOut, RefOut, VersionStatus
from visiofirm.sdk._http import Json
from visiofirm.sdk._sync.projects.base import ProjectCalls
from visiofirm.sdk.models import VersionDiff, many, one


class VersionCalls(ProjectCalls):
    """A project's dataset versions: commits, tags and what changed between them."""

    def version_status(self, branch: str = "main") -> VersionStatus:
        found = self.client._call("GET", "/projects/{name}/versions", self._path(), params={"branch": branch})
        return one(VersionStatus, found)

    def commit(self, message: str, *, branch: str = "main", allow_empty: bool = False) -> CommitOut:
        """Snapshot the annotations as a dataset version."""
        body: dict[str, Json] = {"message": message, "branch": branch, "allow_empty": allow_empty}
        return one(
            CommitOut,
            self.client._call("POST", "/projects/{name}/versions/commits", self._path(), json=body),
        )

    def log(self, *, ref: str | None = None, limit: int = 20) -> list[CommitOut]:
        params = {"limit": limit, "ref": ref}
        return many(
            CommitOut,
            self.client._call("GET", "/projects/{name}/versions/commits", self._path(), params=params),
        )

    def get_commit(self, sha: str) -> CommitOut:
        return one(
            CommitOut,
            self.client._call("GET", "/projects/{name}/versions/commits/{sha}", self._path(sha=sha)),
        )

    def refs(self, kind: Literal["branch", "tag"] | None = None) -> list[RefOut]:
        """Branches and tags."""
        return many(
            RefOut,
            self.client._call("GET", "/projects/{name}/versions/refs", self._path(), params={"kind": kind}),
        )

    def tag(self, name: str, ref: str | None = None, *, protected: bool = False) -> RefOut:
        """Name a version (default: main's head) so it can be exported reproducibly."""
        body = {"name": name, "ref": ref, "protected": protected}
        return one(
            RefOut, self.client._call("POST", "/projects/{name}/versions/tags", self._path(), json=body)
        )

    def delete_tag(self, name: str) -> Deleted:
        return one(
            Deleted,
            self.client._call("DELETE", "/projects/{name}/versions/tags/{tag}", self._path(tag=name)),
        )

    def diff(self, base: str | None = None, target: str | None = None, *, limit: int = 200) -> VersionDiff:
        """What changed between two versions (default: the last commit and now)."""
        params = {"limit": limit, "from": base, "to": target}
        return one(
            VersionDiff,
            self.client._call("GET", "/projects/{name}/versions/diff", self._path(), params=params),
        )
