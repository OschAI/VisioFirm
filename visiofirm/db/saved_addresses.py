"""The addresses of webhooks and LLM endpoints that were saved before 2.0 noted where they led."""

from __future__ import annotations

import logging
import threading

import httpx
from sqlalchemy import select, update

from visiofirm.core import netguard
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import llm_provider, webhook

logger = logging.getLogger(__name__)
_SAVED = ((webhook, webhook.c.url), (llm_provider, llm_provider.c.base_url))


def settle() -> None:
    """Look each of them up once; what leads nowhere now waits for the next start."""
    for table, url in _SAVED:
        with connection() as conn:
            rows = conn.execute(select(table.c.id, url).where(table.c.inside.is_(None))).all()
        for row_id, address in rows:
            try:
                inside = netguard.leads_inside(address)
            except httpx.InvalidURL:
                inside = False
            if inside is None:
                logger.warning("%s %s leads nowhere now: %s", table.name, row_id, netguard.host_of(address))
                continue
            same = (table.c.id == row_id, url == address, table.c.inside.is_(None))
            with transaction() as conn:
                conn.execute(update(table).where(*same).values(inside=inside))


def settle_later() -> None:
    """Settle them beside the start of the server, which waits for no name server."""
    threading.Thread(target=settle, name="visiofirm-addresses", daemon=True).start()
