"""The arguments of a tool call, read by type: a model sends JSON, and not always what the schema asks for."""

from __future__ import annotations

from typing import TypeVar

from pydantic import ConfigDict, TypeAdapter, ValidationError

T = TypeVar("T")

# A name such as 2024 comes as a number from some models.
_TEXT = TypeAdapter[str](str, config=ConfigDict(coerce_numbers_to_str=True))
_TEXTS = TypeAdapter[list[str]](list[str], config=ConfigDict(coerce_numbers_to_str=True))
_INTEGER = TypeAdapter[int](int)
_INTEGERS = TypeAdapter[list[int]](list[int])
_NUMBER = TypeAdapter[float](float)
_NUMBERS = TypeAdapter[list[float]](list[float])


class Arguments(dict[str, object]):
    """One call's arguments.

    A required one that is missing is a KeyError and one of another type a TypeError; the model is
    told either as "Bad arguments". One given as null is as good as left out.
    """

    def read(self, key: str, kind: TypeAdapter[T]) -> T:
        try:
            return kind.validate_python(self[key])
        except ValidationError as exc:
            raise TypeError(f"{key}: {exc.errors()[0]['msg']}") from exc

    def maybe(self, key: str, kind: TypeAdapter[T]) -> T | None:
        return None if self.get(key) is None else self.read(key, kind)

    def text(self, key: str) -> str:
        return self.read(key, _TEXT)

    def maybe_text(self, key: str) -> str | None:
        return self.maybe(key, _TEXT)

    def texts(self, key: str) -> list[str]:
        return self.read(key, _TEXTS)

    def maybe_texts(self, key: str) -> list[str] | None:
        return self.maybe(key, _TEXTS)

    def integer(self, key: str, default: int | None = None) -> int:
        found = self.maybe_integer(key)
        if found is not None:
            return found
        return self.read(key, _INTEGER) if default is None else default

    def maybe_integer(self, key: str) -> int | None:
        return self.maybe(key, _INTEGER)

    def maybe_integers(self, key: str) -> list[int] | None:
        return self.maybe(key, _INTEGERS)

    def number(self, key: str, default: float) -> float:
        found = self.maybe_number(key)
        return default if found is None else found

    def maybe_number(self, key: str) -> float | None:
        return self.maybe(key, _NUMBER)

    def numbers(self, key: str) -> list[float]:
        return self.read(key, _NUMBERS)

    def maybe_numbers(self, key: str) -> list[float] | None:
        return self.maybe(key, _NUMBERS)

    def flag(self, key: str, default: bool = False) -> bool:
        """What :func:`~visiofirm.agent.tools.confirming.check_flags` has let through."""
        found = self.get(key)
        return default if found is None else bool(found)

    def only(self, *keys: str) -> Arguments:
        """Those of ``keys`` that were given."""
        return Arguments({key: self[key] for key in keys if key in self})

    def without(self, *keys: str) -> Arguments:
        return Arguments({key: value for key, value in self.items() if key not in keys})
