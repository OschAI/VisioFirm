"""The blobs of versions: one image's human annotations each, stored once per project under their hash."""

from __future__ import annotations

import json
from collections.abc import Iterable

from sqlalchemy import select

from visiofirm.core.portions import chunked
from visiofirm.core.versions import EMPTY, Content, as_text, blob_hash
from visiofirm.db.engine import connection, insert_ignore, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation_blob


class Blobs:
    def __init__(self, scope: ProjectScope) -> None:
        self._project_id = scope.project_id

    def store(self, contents: Iterable[Content]) -> list[str]:
        """Their hashes; the empty blob needs no row."""
        rows, hashes = {}, []
        for content in contents:
            digest = blob_hash(content)
            hashes.append(digest)
            if content:
                rows[digest] = as_text(content)
        # Label maps make for large blobs: between two chunks another writer gets its turn.
        for chunk in chunked(list(rows.items()), 100):
            with transaction() as conn:
                conn.execute(
                    insert_ignore(conn, annotation_blob),
                    [{"project_id": self._project_id, "hash": h, "content": c} for h, c in chunk],
                )
        return hashes

    def load(self, hashes: Iterable[str]) -> dict[str, Content]:
        """Those that are stored, by hash, and the empty one."""
        found: dict[str, Content] = {EMPTY: []}
        ours = annotation_blob.c.project_id == self._project_id
        for chunk in chunked(sorted(set(hashes) - {EMPTY}), 500):
            these = select(annotation_blob.c.hash, annotation_blob.c.content).where(
                ours, annotation_blob.c.hash.in_(chunk)
            )
            with connection() as conn:
                for digest, content in conn.execute(these):
                    found[digest] = json.loads(content)
        return found
