"""JSON the app gets as text and passes on as an object."""

from __future__ import annotations

from pydantic import TypeAdapter

JSON_OBJECT: TypeAdapter[dict[str, object]] = TypeAdapter(dict[str, object])
