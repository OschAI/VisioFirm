"""PNG files that are nothing but a header, for refusing images by their claimed size.

Not in conftest: importing conftest as ``tests.conftest`` from a test module
runs it a second time, which points the cache somewhere else.
"""

from __future__ import annotations

import struct
import zlib


def claimed_png(width: int, height: int) -> bytes:
    """A PNG of a few bytes whose header claims ``width`` by ``height`` grey pixels, with none behind it."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b""))
        + chunk(b"IEND", b"")
    )
