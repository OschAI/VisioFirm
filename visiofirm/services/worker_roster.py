"""Which workers there are, and what each can run: they say so in Redis for as long as they are alive."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from pydantic import ValidationError

from visiofirm.schemas.base import Schema
from visiofirm.schemas.predictions import DeviceInfo, ModelCatalog

if TYPE_CHECKING:
    from redis import Redis

logger = logging.getLogger(__name__)

WORKER_KEY = "visiofirm:worker"  # with the name of one: what it can run, until it expires
WORKERS_KEY = "visiofirm:workers"  # their names
# One that said nothing for so many beats is gone, or was cut off.
KEPT_BEATS = 6


class Abilities(Schema):
    """What one process can run: by its packages, and its GPU."""

    models: ModelCatalog
    devices: DeviceInfo
    scenes_missing: list[str]


class _Worker(Schema):
    pool: str
    abilities: Abilities


class Roster:
    """This process's entry, if it is a worker, and a look at all of them."""

    def __init__(self, redis: Redis, me: str, *, every: float) -> None:
        self._redis = redis
        self._name = f"{WORKER_KEY}:{me}"
        self._kept_ms = int(KEPT_BEATS * every * 1000)
        self._said: str | None = None

    def join(self, abilities: Abilities, pool: str) -> None:
        self._said = _Worker(pool=pool, abilities=abilities).model_dump_json()
        self.beat()

    def beat(self) -> None:
        if self._said is not None:
            self._redis.set(self._name, self._said, px=self._kept_ms)
            self._redis.sadd(WORKERS_KEY, self._name)

    def leave(self) -> None:
        if self._said is not None:
            self._said = None
            self._redis.delete(self._name)
            self._redis.srem(WORKERS_KEY, self._name)

    def of(self, pool: str) -> list[Abilities]:
        """What each worker of this pool can run."""
        names = sorted(self._redis.smembers(WORKERS_KEY))
        found = []
        for name, said in zip(names, self._redis.mget(names) if names else [], strict=True):
            if said is None:
                # It ended without a word; one that was only cut off comes back with its next beat.
                self._redis.srem(WORKERS_KEY, name)
                continue
            try:
                worker = _Worker.model_validate_json(said)
            except ValidationError as exc:
                logger.warning("A worker of another version is left out: %s", exc)
                continue
            if worker.pool == pool:
                found.append(worker.abilities)
        return found
