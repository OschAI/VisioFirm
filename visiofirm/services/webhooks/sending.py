"""One HTTP request to a receiver, and what may be kept of its answer."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from urllib.parse import urlsplit

import httpx

from visiofirm.core import netguard

REQUEST_TIMEOUT = 10.0  # for each step: connecting, sending, the next bytes of the answer
ATTEMPT_TIMEOUT = 20.0  # for all of one attempt, however slowly the answer drips in
MAX_ANSWER_BYTES = 64 * 1024
MAX_EXCERPT = 1000
TOKEN_LENGTH = 8  # shorter parts of a path are words such as "hook"


def _without_echo(text: str, url: str, signature: str = "") -> str:
    """The text without the signature and what may be a token in the URL, should it repeat them."""
    parts = urlsplit(url)
    in_path = [part for part in (parts.path, *parts.path.split("/")) if len(part) >= TOKEN_LENGTH]
    for sent in filter(None, (signature, signature.partition("=")[2], parts.query, *in_path)):
        text = text.replace(sent, "***")
    return text


def redacted_error(exc: httpx.HTTPError, url: str) -> str:
    text = f"{type(exc).__name__}: {exc}".replace(url, "<url>")
    return " ".join(_without_echo(text, url).replace("\0", "").split())[:500]


def excerpt(answer: httpx.Response, url: str, signature: str) -> str | None:
    """The start of what the receiver said, without what it was sent. No database keeps a NUL."""
    said = _without_echo(answer.text, url, signature).replace("\0", "")
    return said.strip()[:MAX_EXCERPT] or None


def post(url: str, *, content: bytes, headers: Mapping[str, str], local: bool = True) -> httpx.Response:
    """POST and read the start of the answer, within ``ATTEMPT_TIMEOUT`` in all; redirects are not followed."""
    return asyncio.run(_post(url, content, headers, local))


async def _post(url: str, content: bytes, headers: Mapping[str, str], local: bool) -> httpx.Response:
    found: httpx.Response | None = None
    answer = bytearray()
    transport = netguard.AsyncCheckedTransport(url, local=local)
    try:
        # Unpacked, a small answer may be of any size.
        plain = {**headers, "Accept-Encoding": "identity"}
        async with (
            asyncio.timeout(ATTEMPT_TIMEOUT),
            httpx.AsyncClient(transport=transport, timeout=REQUEST_TIMEOUT) as client,
            client.stream("POST", url, content=content, headers=plain) as found,
        ):
            async for block in found.aiter_raw():
                if "content-encoding" in found.headers:
                    break
                answer += block
                if len(answer) >= MAX_ANSWER_BYTES:
                    break
    except TimeoutError:
        if found is None:
            raise httpx.ReadTimeout(f"no answer within {ATTEMPT_TIMEOUT:g} s") from None
    except httpx.HTTPError:
        if found is None:
            raise
        # The status is the answer; what else it had to say is only for the log.
    kind = found.headers.get("content-type", "text/plain")
    return httpx.Response(found.status_code, content=bytes(answer), headers={"content-type": kind})
