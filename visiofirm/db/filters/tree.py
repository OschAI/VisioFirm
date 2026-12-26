"""A filter as a tree of rules. Each kind of rule is a class that knows its own condition on ``image``.

What a person asked for is read and checked by :mod:`visiofirm.services.filter_rules`,
which gives these: here a class, a task or a person is known to exist, and a value has its type.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

from sqlalchemy import and_, false, not_, or_
from sqlalchemy.sql import ColumnElement

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope


class Rule(Protocol):
    def condition(self, scope: ProjectScope) -> ColumnElement[bool] | None:
        """What holds for the images the rule lets through; ``None`` when it asks nothing.

        For every other image it is false and never NULL, whose opposite would not be true either.
        """


@dataclass(frozen=True, slots=True)
class RuleGroup:
    """Rules combined; ``not`` lets through what its rules together do not. One without rules asks nothing."""

    op: Literal["and", "or", "not"]
    rules: tuple[Rule, ...]

    def condition(self, scope: ProjectScope) -> ColumnElement[bool] | None:
        found = [asked for rule in self.rules if (asked := rule.condition(scope)) is not None]
        if not found:
            return None
        if self.op == "or":
            return or_(*found)
        return and_(*found) if self.op == "and" else not_(and_(*found))


@dataclass(frozen=True, slots=True)
class Nothing:
    """Lets no image through; its opposite lets every one through."""

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return false()


def opposite(rule: Rule) -> RuleGroup:
    """What ``rule`` does not let through."""
    return RuleGroup("not", (rule,))
