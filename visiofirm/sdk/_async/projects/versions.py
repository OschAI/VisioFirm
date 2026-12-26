"""A project's dataset versions: commits, tags and what changed between them."""

from __future__ import annotations

from typing import Literal

from visiofirm.schemas.base import Deleted
from visiofirm.schemas.versions import CommitOut, RefOut, VersionStatus
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._http import Json
from visiofirm.sdk.models import VersionDiff, many, one


class AsyncVersionCalls(AsyncProjectCalls):
    """A project's dataset versions: commits, tags and what changed between them."""

    async def version_status(self, branch: str = "main") -> VersionStatus:
        found = await self.client._call(
            "GET", "/projects/{name}/versions", self._path(), params={"branch": branch}
        )
        return one(VersionStatus, found)

    async def commit(self, message: str, *, branch: str = "main", allow_empty: bool = False) -> CommitOut:
        """Snapshot the annotations as a dataset version."""
        body: dict[str, Json] = {"message": message, "branch": branch, "allow_empty": allow_empty}
        return one(
            CommitOut,
            await self.client._call("POST", "/projects/{name}/versions/commits", self._path(), json=body),
        )

    async def log(self, *, ref: str | None = None, limit: int = 20) -> list[CommitOut]:
        params = {"limit": limit, "ref": ref}
        return many(
            CommitOut,
            await self.client._call("GET", "/projects/{name}/versions/commits", self._path(), params=params),
        )

    async def get_commit(self, sha: str) -> CommitOut:
        return one(
            CommitOut,
            await self.client._call("GET", "/projects/{name}/versions/commits/{sha}", self._path(sha=sha)),
        )

    async def refs(self, kind: Literal["branch", "tag"] | None = None) -> list[RefOut]:
        """Branches and tags."""
        return many(
            RefOut,
            await self.client._call(
                "GET", "/projects/{name}/versions/refs", self._path(), params={"kind": kind}
            ),
        )

    async def tag(self, name: str, ref: str | None = None, *, protected: bool = False) -> RefOut:
        """Name a version (default: main's head) so it can be exported reproducibly."""
        body = {"name": name, "ref": ref, "protected": protected}
        return one(
            RefOut, await self.client._call("POST", "/projects/{name}/versions/tags", self._path(), json=body)
        )

    async def delete_tag(self, name: str) -> Deleted:
        return one(
            Deleted,
            await self.client._call("DELETE", "/projects/{name}/versions/tags/{tag}", self._path(tag=name)),
        )

    async def diff(
        self, base: str | None = None, target: str | None = None, *, limit: int = 200
    ) -> VersionDiff:
        """What changed between two versions (default: the last commit and now)."""
        params = {"limit": limit, "from": base, "to": target}
        return one(
            VersionDiff,
            await self.client._call("GET", "/projects/{name}/versions/diff", self._path(), params=params),
        )
