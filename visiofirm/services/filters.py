"""The image browser's filter compiler and sort resolver.

One engine turns the browser's structured filter tree (``filter=`` JSON),
its legacy query parameters and W14b's ``col.<key>`` column filters into
SQLAlchemy conditions that run unchanged on SQLite and PostgreSQL. The image
page, counts, position and bulk "all matching" actions all go through it, so
they agree by construction.

Filter tree shape::

    {"op": "and", "rules": [
        {"key": "class", "op": "eq", "value": "car"},
        {"op": "or", "rules": [
            {"key": "confidence", "op": "gte", "value": 0.7},
            {"key": "attribute", "name": "occluded", "op": "exists", "value": False},
        ]},
        {"key": "updated", "op": "between", "value": ["2026-01-01", "2026-01-31"], "tz": "Europe/Paris"},
    ]}
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any, Literal

from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import (
    DateTime,
    Float,
    Integer,
    Interval,
    Text,
    and_,
    case,
    cast,
    exists,
    extract,
    false,
    func,
    literal,
    not_,
    or_,
    select,
    true,
)
from sqlalchemy.sql import ColumnElement

from visiofirm.days import day_start, zone
from visiofirm.db.engine import among, connection, get_engine
from visiofirm.db.repository import ImageFilter, ProjectRepository
from visiofirm.db.tables import (
    annotation,
    annotation_flag,
    annotation_set,
    column_value,
    image,
    image_comment,
    item_response,
    project_column,
    project_task,
    users,
    video_track,
)
from visiofirm.errors import ValidationFailed
from visiofirm.fields import DATE_TYPES, AttributeDef, moment_of
from visiofirm.schemas import FilterGroup, FilterNode, FilterRule

COLUMN_OPS = frozenset({"eq", "ne", "in", "gte", "gt", "lte", "lt", "contains", "has", "exists"})
NUMERIC_COLUMNS = frozenset({"number", "percent", "ratio", "boolean"})
STATUS_VALUES = ("done", "pre_annotated", "unannotated")
STAGES = ("new", "in_progress", "submitted", "in_review", "rework", "done")
# :data:`visiofirm.fields.DATE_TIME` for PostgreSQL, with every time of day and offset in range.
_OFFSET = r"[+-]([01][0-9]|2[0-3]):[0-5][0-9]"
_DATE_TIME_IN_RANGE = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}([T ]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9](\.[0-9]{1,6})?)?"
    rf"(Z|{_OFFSET})?)?$"
)


# --------------------------------------------------------------- parsing
def parse_filter_param(raw: str) -> FilterNode:
    """Parse one ``filter=`` value given as JSON."""
    text = raw.strip()
    if not text:
        raise ValidationFailed("An empty filter")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationFailed("filter must be JSON (a filter tree)", filter=raw[:200]) from exc
    return parse_filter_data(data)


def parse_filter_data(data: object) -> FilterNode:
    """Validate a filter tree from JSON data."""
    data = _normalise_tree(data)
    try:
        return _NODE.validate_python(data)
    except ValidationError as exc:
        raise ValidationFailed(
            "Invalid filter tree", errors=exc.errors(include_url=False, include_context=False)
        ) from None


_NODE: TypeAdapter[FilterRule | FilterGroup] = TypeAdapter(FilterNode)


def _normalise_tree(data: object) -> object:
    """Accept ``{"and": [...]}`` / ``{"or": [...]}`` and bare lists as shorthand."""
    if isinstance(data, list):
        return {"op": "and", "rules": [_normalise_tree(item) for item in data]}
    if not isinstance(data, dict):
        return data
    for name in ("and", "or", "not"):
        if name in data and "rules" not in data and "key" not in data:
            rest = {k: v for k, v in data.items() if k != name}
            if rest:
                raise ValidationFailed("A filter group takes only op and rules", keys=sorted(rest))
            children = data[name]
            if not isinstance(children, list):
                raise ValidationFailed("A filter group's rules must be a list", op=name)
            return {"op": name, "rules": [_normalise_tree(item) for item in children]}
    if "rules" in data and isinstance(data["rules"], list):
        return {
            **data,
            "op": data.get("op", "and"),
            "rules": [_normalise_tree(item) for item in data["rules"]],
        }
    return data


def parse_column_expression(expression: str) -> tuple[str, str, str]:
    """``col.<key>[__op]=value`` -> (key, op, value)."""
    if "=" not in expression:
        raise ValidationFailed("A column filter is col.<key>[__op]=value", filter=expression)
    left, value = expression.split("=", 1)
    if left.startswith("col."):
        left = left[4:]
    if not left:
        raise ValidationFailed("A column filter needs a column key", filter=expression)
    if "__" in left:
        key, op = left.rsplit("__", 1)
    else:
        key, op = left, "eq"
    if op not in COLUMN_OPS or not key:
        raise ValidationFailed("Unknown column filter operator", filter=expression, operator=op)
    return key, op, value


# ------------------------------------------------------------ small helpers
def _dialect() -> str:
    return get_engine().dialect.name


def _like_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _like(column: ColumnElement[Any], needle: str) -> ColumnElement[bool]:
    return column.like(f"%{_like_literal(needle)}%", escape="\\")


def _as_list(value: JsonValue, *, key: str) -> list[JsonValue]:
    if isinstance(value, list):
        return list(value)
    if isinstance(value, tuple):
        return list(value)
    if value is None:
        raise ValidationFailed("The rule needs a value", key=key)
    return [value]


def _as_str(value: JsonValue, *, key: str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    raise ValidationFailed("The rule needs a text value", key=key)


def _as_number(value: JsonValue, *, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        try:
            return float(str(value))
        except (TypeError, ValueError):
            raise ValidationFailed("The rule needs a number", key=key, value=value) from None
    return float(value)


def _as_bool(value: JsonValue, *, key: str, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    lowered = str(value).strip().lower()
    if lowered in ("true", "1", "yes", "on"):
        return True
    if lowered in ("false", "0", "no", "off"):
        return False
    raise ValidationFailed("The rule needs true or false", key=key, value=value)


def _parse_dt(value: JsonValue, tz: tzinfo = UTC, *, end: bool = False) -> datetime:
    """A rule's date or date-time of ``tz``, in UTC; a bare date starts, or with ``end`` ends, its day."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationFailed("A date is YYYY-MM-DD or ISO datetime", value=value)
    try:
        if tz is UTC or len(value.strip()) != 10:
            return moment_of(value, end=end, tz=tz)
        day = date.fromisoformat(value.strip())
    except ValueError:
        raise ValidationFailed("A date is YYYY-MM-DD or ISO datetime", value=value) from None
    try:
        return (
            day_start(day + timedelta(days=1), tz) - timedelta(microseconds=1) if end else day_start(day, tz)
        )
    except OverflowError:  # the first or the last day there is
        return (datetime.max if end else datetime.min).replace(tzinfo=UTC)


def _instant(value: JsonValue, *, end: bool = False) -> float:
    """The same as seconds since 1970."""
    return _parse_dt(value, end=end).timestamp()


def _during(expr: ColumnElement[float], value: JsonValue) -> ColumnElement[bool]:
    """``expr`` (seconds since 1970) is the moment ``value`` names, or within its day."""
    return and_(expr >= _instant(value), expr <= _instant(value, end=True))


def _instant_condition(expr: ColumnElement[float], rule: FilterRule, *, key: str) -> ColumnElement[bool]:
    """Compare moments, whatever zone each was written in. A bare date in the rule is its whole day (UTC)."""
    op = rule.op
    if op in ("gte", "gt", "lte", "lt"):
        # After a day is after its end; up to a day includes it.
        moment = _instant(rule.value, end=op in ("gt", "lte"))
        return {"gte": expr >= moment, "gt": expr > moment, "lte": expr <= moment, "lt": expr < moment}[op]
    if op == "between":
        bounds = _as_list(rule.value, key=key)
        if isinstance(rule.value, dict):
            bounds = [rule.value.get("from"), rule.value.get("to")]
        if len(bounds) != 2:
            raise ValidationFailed("between takes [from, to]", key=key)
        low, high = sorted(bounds, key=_instant)
        return and_(expr >= _instant(low), expr <= _instant(high, end=True))
    if op in ("eq", "ne", "in", "not_in"):
        found = or_(*(_during(expr, value) for value in _as_list(rule.value, key=key)))
        return found if op in ("eq", "in") else or_(expr.is_(None), not_(found))
    raise ValidationFailed("Not a date operator", key=key, op=op)


def _task_id(repo: ProjectRepository, key: str) -> int:
    with connection() as conn:
        row = conn.execute(
            select(project_task.c.id).where(
                project_task.c.project_id == repo.project_id, project_task.c.key == key
            )
        ).first()
    if row is None:
        raise ValidationFailed("Unknown task", task=key)
    return int(row[0])


def _user_id(value: JsonValue) -> tuple[int, str]:
    """Resolve a username, email or user id; returns (id, username)."""
    if isinstance(value, int) and not isinstance(value, bool):
        with connection() as conn:
            row = conn.execute(select(users.c.id, users.c.username).where(users.c.id == value)).first()
    elif isinstance(value, str) and value.strip():
        needle = value.strip().lower()
        with connection() as conn:
            row = conn.execute(
                select(users.c.id, users.c.username).where(
                    or_(func.lower(users.c.username) == needle, func.lower(users.c.email) == needle)
                )
            ).first()
    else:
        raise ValidationFailed("A person is a username or user id", value=value)
    if row is None:
        raise ValidationFailed("Unknown user", user=value)
    return int(row[0]), str(row[1])


# ------------------------------------------------------- JSON value access
def _json_type_expr(column: ColumnElement[Any], key: str, dialect: str) -> ColumnElement[Any]:
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import JSONB

        return func.jsonb_typeof(cast(column, JSONB).op("->")(key))
    return func.json_type(column, f'$."{key}"')


def _json_text_expr(column: ColumnElement[Any], key: str, dialect: str) -> ColumnElement[Any]:
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import JSONB

        return cast(column, JSONB).op("->>")(key)
    return cast(func.json_extract(column, f'$."{key}"'), Text)


def _json_number_expr(column: ColumnElement[Any], key: str, dialect: str) -> ColumnElement[Any]:
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import JSONB

        base = cast(column, JSONB)
        kind = func.jsonb_typeof(base.op("->")(key))
        return cast(case((kind == "number", base.op("->>")(key)), else_=None), Float)
    kind = func.json_type(column, f'$."{key}"')
    extracted = func.json_extract(column, f'$."{key}"')
    return cast(case((kind.in_(("integer", "real")), extracted), else_=None), Float)


def _json_instant_expr(column: ColumnElement[str | None], key: str, dialect: str) -> ColumnElement[float]:
    """A stored date or date-time as seconds since 1970, as :func:`visiofirm.fields.instant` reads it.

    Anything else, such as what a field held before it became a date, is NULL.
    """
    text = cast(_json_text_expr(column, key, dialect), Text)
    if dialect != "postgresql":
        return func.vf_instant(text)  # registered by visiofirm.db.engine
    # PostgreSQL fails the whole query on a value it cannot cast, so each is checked first: its
    # spelling, then that adding up its year, month and day comes back to the same date. An offset
    # is applied by hand: it may be under a day, where a timestamp takes less than 16 hours.
    year, month, day = (cast(func.substr(text, *part), Integer) for part in ((1, 4), (6, 2), (9, 2)))
    added_up = literal(datetime(2000, 1, 1)) + func.make_interval(year - 2000, month - 1, 0, day - 1)
    offset = case(
        (text.regexp_match(f"{_OFFSET}$"), extract("epoch", cast(func.right(text, 6), Interval))), else_=0
    )
    local = extract("epoch", cast(func.regexp_replace(text, f"(Z|{_OFFSET})$", ""), DateTime()))
    return cast(
        case(
            (not_(text.regexp_match(_DATE_TIME_IN_RANGE)), None),
            (func.to_char(added_up, "YYYY-MM-DD") != func.substr(text, 1, 10), None),
            else_=local - offset,
        ),
        Float,
    )


def _json_contains_expr(
    column: ColumnElement[Any], key: str, value: JsonValue, dialect: str
) -> ColumnElement[bool]:
    """A multi value (JSON array) contains the string ``value``."""
    raw = _as_str(value, key=key)
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import JSONB

        base = cast(column, JSONB)
        return and_(
            func.jsonb_typeof(base.op("->")(key)) == "array", func.jsonb_exists(base.op("->")(key), raw)
        )
    path = f'$."{key}"'
    each = func.json_each(column, path).table_valued("value").alias("vf_item")
    return and_(
        func.json_type(column, path) == "array",
        exists(select(1).select_from(each).where(cast(each.c.value, Text) == raw)),
    )


def _json_exists_expr(column: ColumnElement[Any], key: str, dialect: str) -> ColumnElement[bool]:
    kind = _json_type_expr(column, key, dialect)
    text = _json_text_expr(column, key, dialect)
    return and_(kind.is_not(None), kind != "null", text.is_not(None), text != "", text != "[]")


def _field_condition(
    column: ColumnElement[Any], defn: AttributeDef | None, rule: FilterRule, dialect: str
) -> ColumnElement[bool]:
    """A condition on a JSON field value (item field or metadata) for one rule."""
    key = rule.name or ""
    path_key = key
    op = rule.op
    if op == "exists":
        wanted = _as_bool(rule.value, key=rule.key)
        found = _json_exists_expr(column, path_key, dialect)
        return found if wanted else not_(found)
    if defn is not None and defn.type == "multi":
        if op in ("eq", "has"):
            return _json_contains_expr(column, path_key, rule.value, dialect)
        if op == "ne":
            return not_(_json_contains_expr(column, path_key, rule.value, dialect))
        if op in ("in", "not_in"):
            values = _as_list(rule.value, key=rule.key)
            any_of = or_(*[_json_contains_expr(column, path_key, v, dialect) for v in values])
            return any_of if op == "in" else not_(any_of)
        if op == "contains":
            return _json_contains_expr(column, path_key, rule.value, dialect)
    if (defn is not None and defn.type in ("bool", "boolean")) or (
        defn is None and isinstance(rule.value, bool) and op in ("eq", "ne")
    ):
        if op in ("eq", "ne"):
            wanted = _as_bool(rule.value, key=rule.key)
            if dialect == "postgresql":
                from sqlalchemy.dialects.postgresql import JSONB

                base = cast(column, JSONB)
                cond = and_(
                    func.jsonb_typeof(base.op("->")(path_key)) == "boolean",
                    base.op("->>")(path_key) == ("true" if wanted else "false"),
                )
            else:
                kind = func.json_type(column, f'$."{path_key}"')
                cond = and_(
                    kind.in_(("true", "false")),
                    func.json_extract(column, f'$."{path_key}"') == (1 if wanted else 0),
                )
            return cond if op == "eq" else not_(cond)
        if op == "exists":
            wanted = _as_bool(rule.value, key=rule.key)
            found = _json_exists_expr(column, path_key, dialect)
            return found if wanted else not_(found)
        raise ValidationFailed("A boolean field filters on eq, ne or exists", key=rule.key, op=op)
    if defn is not None and defn.type in DATE_TYPES and op != "contains":
        return _instant_condition(_json_instant_expr(column, path_key, dialect), rule, key=rule.key)
    numeric = defn is not None and defn.type in ("number", "count", "rating")
    if numeric or (
        defn is None
        and op in ("eq", "ne", "gte", "gt", "lte", "lt", "between", "in", "not_in")
        and (
            isinstance(rule.value, (int, float))
            and not isinstance(rule.value, bool)
            or (
                isinstance(rule.value, list)
                and rule.value
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in rule.value)
            )
        )
    ):
        expr = _json_number_expr(column, path_key, dialect)
        return _numeric_condition(expr, rule, key=rule.key)
    text = _json_text_expr(column, path_key, dialect)
    return _text_condition(text, rule, key=rule.key)


def _numeric_condition(expr: ColumnElement[Any], rule: FilterRule, *, key: str) -> ColumnElement[bool]:
    op = rule.op
    if op == "between":
        if isinstance(rule.value, list) and len(rule.value) == 2:
            low, high = (_as_number(v, key=key) for v in rule.value)
        elif isinstance(rule.value, dict):
            low = _as_number(rule.value.get("from", rule.value.get("min")), key=key)  # type: ignore[arg-type]
            high = _as_number(rule.value.get("to", rule.value.get("max")), key=key)  # type: ignore[arg-type]
        else:
            raise ValidationFailed("between takes [low, high]", key=key)
        return and_(expr >= min(low, high), expr <= max(low, high))
    if op == "eq":
        return expr == _as_number(rule.value, key=key)
    if op == "ne":
        return expr != _as_number(rule.value, key=key)
    if op in ("gte", "gt", "lte", "lt"):
        number = _as_number(rule.value, key=key)
        return {"gte": expr >= number, "gt": expr > number, "lte": expr <= number, "lt": expr < number}[op]
    if op in ("in", "not_in"):
        numbers = [_as_number(v, key=key) for v in _as_list(rule.value, key=key)]
        found = expr.in_(numbers)
        return found if op == "in" else not_(found)
    raise ValidationFailed("Not a numeric operator", key=key, op=op)


def _text_condition(expr: ColumnElement[Any], rule: FilterRule, *, key: str) -> ColumnElement[bool]:
    op = rule.op
    if op in ("eq", "ne"):
        raw = _as_str(rule.value, key=key)
        found = expr == raw
        return found if op == "eq" else or_(expr.is_(None), expr != raw)
    if op in ("in", "not_in"):
        values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
        found = expr.in_(values)
        return found if op == "in" else or_(expr.is_(None), not_(found))
    if op == "contains":
        needle = _as_str(rule.value, key=key).lower()
        return _like(func.lower(expr), needle)
    if op in ("gte", "gt", "lte", "lt"):
        raw = _as_str(rule.value, key=key)
        return {"gte": expr >= raw, "gt": expr > raw, "lte": expr <= raw, "lt": expr < raw}[op]
    if op == "between":
        values = _as_list(rule.value, key=key)
        if len(values) != 2:
            raise ValidationFailed("between takes [low, high]", key=key)
        low, high = sorted(_as_str(v, key=key) for v in values)
        return and_(expr >= low, expr <= high)
    if op == "exists":
        wanted = _as_bool(rule.value, key=key)
        found = and_(expr.is_not(None), expr != "")
        return found if wanted else not_(found)
    raise ValidationFailed("Not a text operator", key=key, op=op)


# ------------------------------------------------------------ column filters
def column_conditions(
    repo: ProjectRepository, filters: Sequence[tuple[str, str, str]]
) -> list[ColumnElement[bool]]:
    """W14b's ``col.<key>`` filters compiled against materialised ``column_value`` rows."""
    conditions: list[ColumnElement[bool]] = []
    with connection() as conn:
        for key, op, raw in filters:
            row = (
                conn.execute(
                    select(project_column.c.id, project_column.c.format, project_column.c.filterable).where(
                        project_column.c.project_id == repo.project_id, project_column.c.key == key
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                raise ValidationFailed("Unknown column filter", column=key)
            if not row["filterable"]:
                raise ValidationFailed("This column is not filterable", column=key)
            numeric = row["format"] in NUMERIC_COLUMNS
            base = (column_value.c.column_id == row["id"], column_value.c.image_id == image.c.id)

            def exists_with(*cond: ColumnElement[bool], base: tuple = base) -> ColumnElement[bool]:
                return select(column_value.c.id).where(*base, *cond).exists()

            if op == "exists":
                wanted = raw.strip().lower() in ("1", "true", "yes")
                any_value = or_(column_value.c.num.is_not(None), column_value.c.text.is_not(None))
                found = exists_with(any_value)
                conditions.append(found if wanted else ~found)
                continue
            if row["format"] in DATE_TYPES and op not in ("contains", "has"):
                # ``num`` holds the moment; ``ne`` also finds what has no date.
                positive = {"ne": "eq"}.get(op, op)
                values: JsonValue = [v.strip() for v in raw.split(",")] if op in ("eq", "ne", "in") else raw
                moments = FilterRule(key=f"col.{key}", op=positive, value=values)
                found = exists_with(_instant_condition(column_value.c.num, moments, key=moments.key))
                conditions.append(~found if op == "ne" else found)
                continue
            if op in ("gte", "gt", "lte", "lt"):
                try:
                    number = float(raw)
                except ValueError:
                    raise ValidationFailed(
                        "A range column filter needs a number", column=key, value=raw
                    ) from None
                target = column_value.c.num
                cond = {
                    "gte": target >= number,
                    "gt": target > number,
                    "lte": target <= number,
                    "lt": target < number,
                }[op]
                conditions.append(exists_with(cond))
                continue
            if op == "contains":
                needle = raw.lower()
                conditions.append(
                    exists_with(
                        column_value.c.text.is_not(None),
                        func.lower(column_value.c.text).like(f"%{_like_literal(needle)}%", escape="\\"),
                    )
                )
                continue
            if op == "has":
                needle = raw.strip().lower()
                if not needle:
                    raise ValidationFailed("A has column filter needs a value", column=key)
                escaped = _like_literal(needle)
                lowered = func.lower(column_value.c.text)
                conditions.append(
                    exists_with(
                        column_value.c.text.is_not(None),
                        or_(
                            lowered == needle,
                            lowered.like(f"{escaped}, %", escape="\\"),
                            lowered.like(f"%, {escaped}", escape="\\"),
                            lowered.like(f"%, {escaped}, %", escape="\\"),
                        ),
                    )
                )
                continue
            if op in ("eq", "ne", "in"):
                values = [raw]
                if op == "in" or (op == "eq" and "," in raw and not numeric):
                    values = [part.strip() for part in raw.split(",") if part.strip()]
                if numeric:
                    try:
                        numbers = [float(part) for part in values]
                    except ValueError:
                        cond = column_value.c.text.in_(values)
                    else:
                        cond = column_value.c.num.in_(numbers)
                else:
                    cond = column_value.c.text.in_(values)
                found = exists_with(cond)
                conditions.append(~found if op == "ne" else found)
                continue
            raise ValidationFailed("Unknown column filter operator", column=key, operator=op)
    return conditions


# ------------------------------------------------------------ rule compiler
@dataclass(slots=True)
class _CompileContext:
    repo: ProjectRepository
    dialect: str
    task_cache: dict[str, int]
    class_schemas: dict[int, dict[str, Any]] | None = None

    def task_id(self, key: str | None) -> int | None:
        if not key:
            return None
        if key not in self.task_cache:
            self.task_cache[key] = _task_id(self.repo, key)
        return self.task_cache[key]

    def has(
        self,
        *conditions: ColumnElement[bool],
        task: str | None = None,
        scope: bool = True,
    ) -> ColumnElement[bool]:
        scope_conditions: list[ColumnElement[bool]] = [annotation.c.image_id == image.c.id]
        if scope:
            scope_conditions.append(self.repo.in_scope(annotation))
        task_id = self.task_id(task)
        if task_id is not None:
            scope_conditions.append(annotation.c.task_id == task_id)
        return select(annotation.c.id).where(*scope_conditions, *conditions).exists()

    def class_defs(self, name: str | None, class_name: str | None) -> dict[str, list[AttributeDef]]:
        if self.class_schemas is None:
            self.class_schemas = self.repo.class_schemas_by_task()
        schemas_by_task = self.class_schemas
        if self.repo.scope is not None:
            schemas_by_task = {self.repo.scope.task_id: schemas_by_task.get(self.repo.scope.task_id, {})}
        task_id = self.task_id(name)
        if task_id is not None:
            schemas_by_task = {task_id: schemas_by_task.get(task_id, {})}
        out: dict[str, list[AttributeDef]] = {}
        for by_class in schemas_by_task.values():
            for cls, schema in by_class.items():
                if class_name is not None and cls != class_name:
                    continue
                for defn in schema.attributes:
                    out.setdefault(defn.key, []).append(defn)
        if class_name is not None and not any(
            class_name in by_class for by_class in schemas_by_task.values()
        ):
            raise ValidationFailed("Unknown class", **{"class": class_name})
        return out


def _compile_rule(ctx: _CompileContext, rule: FilterRule) -> ColumnElement[bool]:
    key = rule.key
    repo = ctx.repo
    dialect = ctx.dialect
    if key == "class":
        if rule.op in ("exists",):
            wanted = _as_bool(rule.value, key=key)
            found = ctx.has(annotation.c.label.is_not(None), task=rule.task)
            return found if wanted else not_(found)
        values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
        found = ctx.has(annotation.c.label.in_(values), task=rule.task)
        return found if rule.op not in ("ne", "not_in") else not_(found)
    if key == "attribute":
        if not rule.name:
            raise ValidationFailed("An attribute rule names the attribute in name", key=key)
        defs_by_key = ctx.class_defs(rule.task, rule.class_name)
        defs = defs_by_key.get(rule.name)
        if not defs:
            raise ValidationFailed("Unknown attribute filter", attribute=rule.name, known=sorted(defs_by_key))
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            parts = [
                and_(
                    annotation.c.attributes.is_not(None),
                    _json_exists_expr(annotation.c.attributes, rule.name, dialect),
                )
            ]
            if rule.class_name is not None:
                parts.append(annotation.c.label == rule.class_name)
            found = ctx.has(*parts, task=rule.task)
            return found if wanted else not_(found)
        if rule.op in ("in", "not_in"):
            values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
            branches = []
            for raw in values:
                try:
                    branches.append(
                        and_(
                            annotation.c.attributes.is_not(None),
                            *_attr_conditions(
                                annotation.c.attributes, [(rule.name, raw)], defs_by_key, dialect
                            ),
                        )
                    )
                except ValidationFailed:
                    continue
            if not branches:
                raise ValidationFailed("The value does not fit the attribute's type", attribute=rule.name)
            extra = [annotation.c.label == rule.class_name] if rule.class_name else []
            found = ctx.has(or_(*branches), *extra, task=rule.task)
            return found if rule.op == "in" else not_(found)
        raw_value = (
            _as_str(rule.value, key=key)
            if not isinstance(rule.value, bool)
            else ("true" if rule.value else "false")
        )
        if isinstance(rule.value, list):
            raw_value = ", ".join(str(v) for v in rule.value)
        base = [
            annotation.c.attributes.is_not(None),
            *_attr_conditions(annotation.c.attributes, [(rule.name, raw_value)], defs_by_key, dialect),
        ]
        if rule.class_name is not None:
            base.append(annotation.c.label == rule.class_name)
        found = ctx.has(*base, task=rule.task)
        return not_(found) if rule.op == "ne" else found
    if key == "tag":
        from visiofirm.schema.service import build_document

        doc = build_document(repo)
        fields = {defn.key: defn for defn in doc.fields}
        if rule.name:
            defn = fields.get(rule.name)
            if defn is None:
                raise ValidationFailed("Unknown item field", field=rule.name, known=sorted(fields))
            chosen = [defn]
        else:
            chosen = [defn for defn in doc.fields if (defn.group or "").lower() == "tags"]
            if not chosen:
                chosen = [defn for defn in doc.fields if defn.key in ("tags", "tag")]
            if not chosen:
                raise ValidationFailed(
                    "This project has no tag fields: add a choice or multi field in the group Tags",
                    tag_fields=[],
                )
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            checks = [
                _response_exists(
                    item_response.c["values"],
                    defn,
                    rule.model_copy(update={"op": "exists", "value": True}),
                    None,
                    dialect,
                )
                for defn in chosen
            ]
            return or_(*checks) if wanted else and_(*[not_(check) for check in checks])
        values = _as_list(rule.value, key=key)
        positive = rule
        if rule.op == "ne":
            positive = rule.model_copy(update={"op": "eq"})
        elif rule.op == "not_in":
            positive = rule.model_copy(update={"op": "eq"})
        elif rule.op == "in":
            positive = rule.model_copy(update={"op": "eq"})
        branches = []
        for defn in chosen:
            for value in values:
                branches.append(
                    _response_exists(
                        item_response.c["values"],
                        defn,
                        positive,
                        value,
                        dialect,
                    )
                )
        found = or_(*branches)
        return not_(found) if rule.op in ("ne", "not_in") else found
    if key == "field":
        from visiofirm.schema.service import build_document

        doc = build_document(repo)
        fields = {defn.key: defn for defn in doc.fields}
        if not rule.name:
            raise ValidationFailed("A field rule names the item field in name", key=key)
        defn = fields.get(rule.name)
        if defn is None:
            raise ValidationFailed("Unknown item field", field=rule.name, known=sorted(fields))
        return _response_exists(
            item_response.c["values"],
            defn,
            rule,
            rule.value,
            dialect,
            values=rule.op in ("in", "not_in"),
        )
    if key == "meta":
        if not rule.name:
            raise ValidationFailed("A metadata rule names the key in name", key=key)
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = and_(image.c.meta.is_not(None), _json_exists_expr(image.c.meta, rule.name, dialect))
            return found if wanted else not_(found)
        condition = _field_condition(image.c.meta, None, rule, dialect)
        return and_(image.c.meta.is_not(None), condition)
    if key == "col" or key.startswith("col."):
        column_key = rule.column or rule.name
        op = rule.op
        if key.startswith("col."):
            rest = key[4:]
            if "__" in rest and op == "eq":
                rest, op = rest.rsplit("__", 1)
            column_key = column_key or rest
        if not column_key:
            raise ValidationFailed("A col rule names the custom column", key=key)
        if op not in COLUMN_OPS:
            raise ValidationFailed("Unknown column filter operator", column=column_key, operator=op)
        raw = rule.value
        if isinstance(raw, bool):
            raw_text = "1" if raw else "0"
        elif isinstance(raw, list):
            raw_text = ",".join(str(v) for v in raw)
        elif raw is None:
            raw_text = ""
        else:
            raw_text = str(raw)
        return and_(*column_conditions(repo, [(column_key, op, raw_text)]))
    if key == "annotator":
        values = _as_list(rule.value, key=key)
        ids = [_user_id(value)[0] for value in values]
        cond = or_(
            select(annotation.c.id)
            .where(
                annotation.c.image_id == image.c.id,
                annotation.c.confidence.is_(None),
                annotation.c.user_id.in_(ids),
            )
            .exists(),
            select(annotation_set.c.id)
            .where(annotation_set.c.image_id == image.c.id, annotation_set.c.owner_id.in_(ids))
            .exists(),
        )
        return not_(cond) if rule.op in ("ne", "not_in") else cond
    if key == "reviewer":
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            return image.c.reviewed_by.is_not(None) if wanted else image.c.reviewed_by.is_(None)
        values = _as_list(rule.value, key=key)
        ids = [_user_id(value)[0] for value in values]
        found = image.c.reviewed_by.in_(ids)
        return not_(found) if rule.op in ("ne", "not_in") else found
    if key == "status":
        values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
        for value in values:
            if value not in STATUS_VALUES:
                raise ValidationFailed("status is done, pre_annotated or unannotated", value=value)
        found = or_(*[repo._status_condition(value) for value in values])  # type: ignore[arg-type]
        return not_(found) if rule.op in ("ne", "not_in") else found
    if key == "stage":
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = image.c.stage.is_not(None)
            return found if wanted else not_(found)
        values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
        for value in values:
            if value not in STAGES:
                raise ValidationFailed("Unknown workflow stage", stage=value, known=list(STAGES))
        found = image.c.stage.in_(values)
        return not_(found) if rule.op in ("ne", "not_in") else found
    if key == "confidence":
        if rule.op in ("eq", "ne", "gte", "gt", "lte", "lt", "between", "in", "not_in"):
            cond = _numeric_condition(annotation.c.confidence, rule, key=key)
            extra = [annotation.c.confidence.is_not(None)]
            if rule.task:
                extra.append(annotation.c.task_id == ctx.task_id(rule.task))
            found = (
                select(annotation.c.id)
                .where(annotation.c.image_id == image.c.id, repo.in_scope(annotation), *extra, cond)
                .exists()
            )
            return not_(found) if rule.op in ("ne", "not_in") else found
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = ctx.has(annotation.c.confidence.is_not(None), task=rule.task)
            return found if wanted else not_(found)
        raise ValidationFailed("Not a confidence operator", key=key, op=rule.op)
    if key == "agreement":
        column = image.c.agreement_ai if rule.target == "agreement_ai" else image.c.agreement
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = column.is_not(None)
            return found if wanted else not_(found)
        return _numeric_condition(column, rule, key=key)
    if key == "comments":
        issue = rule.kind == "issue"
        base = [
            image_comment.c.image_id == image.c.id,
            image_comment.c.parent_id.is_(None),
            image_comment.c.resolved_at.is_(None),
        ]
        if issue:
            base.append(image_comment.c.kind == "issue")
        elif rule.kind == "comment":
            base.append(image_comment.c.kind == "comment")
        count = select(func.count(image_comment.c.id)).where(*base).scalar_subquery()
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = count > 0
            return found if wanted else not_(found)
        return _numeric_condition(count, rule, key=key)
    if key == "size":
        dimension = rule.dimension or "area"
        width, height = image.c.width, image.c.height
        expr = {
            "width": width,
            "height": height,
            "area": width * height,
            "min_side": case((width < height, width), else_=height),
            "max_side": case((width > height, width), else_=height),
        }[dimension]
        return _numeric_condition(expr, rule, key=key)
    if key == "origin":
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = ctx.has(annotation.c.origin.is_not(None), task=rule.task)
            return found if wanted else not_(found)
        values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
        if rule.op == "contains":
            conds = [
                func.lower(annotation.c.origin).like(f"%{_like_literal(v.lower())}%", escape="\\")
                for v in values
            ]
            found = ctx.has(or_(*conds), task=rule.task)
        else:
            conds = [func.lower(annotation.c.origin).like(v.replace("*", "%").lower()) for v in values]
            found = ctx.has(or_(*conds), task=rule.task)
        return not_(found) if rule.op in ("ne", "not_in") else found
    if key == "updated":
        column = image.c.updated_at
        tz = zone(rule.tz)
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = column.is_not(None)
            return found if wanted else not_(found)
        if rule.op == "between":
            values = rule.value
            if isinstance(values, list) and len(values) == 2:
                raw_from, raw_to = values
            elif isinstance(values, dict):
                raw_from, raw_to = values.get("from"), values.get("to")
            else:
                raise ValidationFailed("updated between takes [from, to]", key=key)
            low = _parse_dt(raw_from, tz)  # type: ignore[arg-type]
            high = _parse_dt(raw_to, tz, end=True)  # type: ignore[arg-type]
            return and_(column.is_not(None), column >= low, column <= high)
        if rule.op in ("gte", "gt", "lte", "lt"):
            value = _parse_dt(rule.value, tz, end=rule.op in ("gt", "lte"))
            return {
                "gte": lambda: and_(column.is_not(None), column >= value),
                "gt": lambda: and_(column.is_not(None), column > value),
                "lte": lambda: and_(column.is_not(None), column <= value),
                "lt": lambda: and_(column.is_not(None), column < value),
            }[rule.op]()
        raise ValidationFailed("Not an updated operator", key=key, op=rule.op)
    if key == "similarity":
        return _similarity_condition(repo, rule)
    if key == "text":
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = ctx.has(annotation.c.text.is_not(None), task=rule.task)
            return found if wanted else not_(found)
        if rule.op == "contains":
            needle = _as_str(rule.value, key=key).lower()
            found = ctx.has(
                annotation.c.text.is_not(None),
                func.lower(annotation.c.text).like(f"%{_like_literal(needle)}%", escape="\\"),
                task=rule.task,
            )
            return found
        if rule.op in ("eq", "ne"):
            raw = _as_str(rule.value, key=key)
            found = ctx.has(annotation.c.text == raw, task=rule.task)
            return found if rule.op == "eq" else not_(found)
        raise ValidationFailed("A text rule filters with contains, eq, ne or exists", key=key, op=rule.op)
    if key == "filename":
        filename = func.substr(image.c.path, len(str(repo.images_dir.resolve())) + 2)
        if rule.op == "contains":
            return _like(func.lower(filename), _as_str(rule.value, key=key).lower())
        if rule.op in ("eq", "ne", "in", "not_in"):
            values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
            found = filename.in_(values)
            return not_(found) if rule.op in ("ne", "not_in") else found
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            return true() if wanted else false()
        raise ValidationFailed("Not a filename operator", key=key, op=rule.op)
    if key == "id":
        return _numeric_condition(image.c.id, rule, key=key)
    if key == "objects":
        count = (
            select(func.count(annotation.c.id))
            .where(
                annotation.c.image_id == image.c.id,
                repo.in_scope(annotation),
                annotation.c.confidence.is_(None),
            )
            .scalar_subquery()
        )
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = count > 0
            return found if wanted else not_(found)
        return _numeric_condition(count, rule, key=key)
    if key == "predictions":
        count = (
            select(func.count(annotation.c.id))
            .where(
                annotation.c.image_id == image.c.id,
                repo.in_scope(annotation),
                annotation.c.confidence.is_not(None),
            )
            .scalar_subquery()
        )
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = count > 0
            return found if wanted else not_(found)
        return _numeric_condition(count, rule, key=key)
    if key == "flagged":
        wanted = _as_bool(rule.value, key=key)
        found = (
            select(annotation_flag.c.id)
            .where(annotation_flag.c.image_id == image.c.id, annotation_flag.c.resolved_at.is_(None))
            .exists()
        )
        return found if wanted else not_(found)
    if key == "split":
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = image.c.split.is_not(None)
            return found if wanted else not_(found)
        values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
        found = image.c.split.in_(values)
        return not_(found) if rule.op in ("ne", "not_in") else found
    if key == "track":
        if rule.op == "exists":
            wanted = _as_bool(rule.value, key=key)
            found = ctx.has(annotation.c.track_id.is_not(None), task=rule.task)
            return found if wanted else not_(found)
        values = [_as_str(v, key=key) for v in _as_list(rule.value, key=key)]
        found = ctx.has(
            annotation.c.track_id.in_(select(video_track.c.id).where(video_track.c.label.in_(values))),
            task=rule.task,
        )
        return not_(found) if rule.op in ("ne", "not_in") else found
    raise ValidationFailed("Unknown filter key", key=key)


def _attr_conditions(
    column: ColumnElement[Any],
    filters: Sequence[tuple[str, str]],
    defs_by_key: dict[str, list[AttributeDef]],
    dialect: str,
) -> list[ColumnElement[bool]]:
    from visiofirm.fields import attribute_conditions

    return attribute_conditions(column, filters, defs_by_key, dialect)


def _response_exists(
    values_column: ColumnElement[Any],
    defn: AttributeDef,
    rule: FilterRule,
    value: JsonValue,
    dialect: str,
    *,
    values: bool = False,
) -> ColumnElement[bool]:
    """Whether an item_response (set 0) matches the rule for ``defn``.

    ``ne``, ``not_in`` and ``exists: false`` hold when no response has the
    matching value (an item without that field matches them).
    """

    def response_for(scoped: FilterRule) -> ColumnElement[bool]:
        if scoped.op == "eq" and defn.type == "multi":
            scoped = scoped.model_copy(update={"op": "has"})
        elif scoped.op == "has" and defn.type != "multi":
            scoped = scoped.model_copy(update={"op": "eq"})
        if scoped.op == "exists":
            found = (
                select(item_response.c.id)
                .where(
                    item_response.c.image_id == image.c.id,
                    item_response.c.set_id == 0,
                    _json_exists_expr(values_column, defn.key, dialect),
                )
                .exists()
            )
            return found if _as_bool(scoped.value, key=scoped.key) else not_(found)
        cond = _field_condition(values_column, defn, scoped, dialect)
        return (
            select(item_response.c.id)
            .where(
                item_response.c.image_id == image.c.id,
                item_response.c.set_id == 0,
                cond,
            )
            .exists()
        )

    scoped = rule.model_copy(update={"name": defn.key, "value": value})
    if scoped.op == "ne":
        return not_(response_for(scoped.model_copy(update={"op": "eq"})))
    if scoped.op == "not_in":
        return not_(response_for(scoped.model_copy(update={"op": "in"})))
    if scoped.op == "in" and isinstance(value, list) and not values:
        items = [item for item in value]
        return (
            or_(*[response_for(scoped.model_copy(update={"op": "eq", "value": item})) for item in items])
            if items
            else false()
        )
    return response_for(scoped)


def _similarity_condition(repo: ProjectRepository, rule: FilterRule) -> ColumnElement[bool]:
    from visiofirm.services import similarity

    meta, matrix = similarity.load_vectors([repo.project_id])
    if not meta:
        raise ValidationFailed("No embeddings yet: build the similarity index first")
    if rule.image is not None and rule.image.strip():
        record = repo.image_by_path(repo.image_path(rule.image))
        if record is None:
            raise ValidationFailed("Image not found in project", image=rule.image)
        index = next((i for i, m in enumerate(meta) if m[0] == record.image_id), None)
        if index is None:
            raise ValidationFailed("That image has no embedding yet; rebuild the index", image=rule.image)
        seed_id = meta[index][0]
        query = matrix[index]
    elif rule.text is not None and rule.text.strip():
        query = similarity.embedder().text(rule.text.strip())
        seed_id = None
    else:
        raise ValidationFailed("A similarity rule needs image or text")
    scores = matrix @ query
    floor = rule.min_score if rule.min_score is not None else 0.0
    ranked = sorted(
        (
            (float(scores[i]), int(meta[i][0]))
            for i in range(len(meta))
            if meta[i][0] != seed_id and float(scores[i]) >= floor
        ),
        reverse=True,
    )
    limit = rule.limit if rule.limit is not None else 1000
    ranked = ranked[:limit]
    ids = [image_id for _, image_id in ranked]
    if not ids:
        return false()
    return among(image.c.id, ids)


def _compile_node(ctx: _CompileContext, node: FilterRule | FilterGroup) -> ColumnElement[bool] | None:
    if isinstance(node, FilterRule):
        return _compile_rule(ctx, node)
    children = [cond for child in node.rules if (cond := _compile_node(ctx, child)) is not None]
    if not children:
        return None
    if node.op == "and":
        return and_(*children) if len(children) > 1 else children[0]
    if node.op == "or":
        return or_(*children) if len(children) > 1 else children[0]
    inner = and_(*children) if len(children) > 1 else children[0]
    return not_(inner)


def conditions(repo: ProjectRepository, f: ImageFilter) -> list[ColumnElement[bool]]:
    """Every condition an :class:`ImageFilter` compiles to (project scope included)."""
    dialect = _dialect()
    ctx = _CompileContext(repo=repo, dialect=dialect, task_cache={})

    def has(*conds: ColumnElement[bool]) -> ColumnElement[bool]:
        return ctx.has(*conds)

    def boxes() -> ColumnElement[int]:
        return (
            select(func.count(annotation.c.id)).where(annotation.c.image_id == image.c.id).scalar_subquery()
        )

    human = annotation.c.confidence.is_(None)
    machine = annotation.c.confidence.is_not(None)
    where: list[ColumnElement[bool]] = [image.c.project_id == repo.project_id]
    if f.annotated is not None:
        where.append(has(human) if f.annotated else not_(has(human)))
    if f.predicted is not None:
        where.append(has(machine) if f.predicted else not_(has(machine)))
    if f.reviewed is not None:
        where.append(image.c.reviewed_at.is_not(None) if f.reviewed else image.c.reviewed_at.is_(None))
    if f.has_class is not None:
        where.append(has(annotation.c.label == f.has_class))
    if f.min_confidence is not None or f.max_confidence is not None:
        bounds: list[ColumnElement[bool]] = [machine]
        if f.min_confidence is not None:
            bounds.append(annotation.c.confidence >= f.min_confidence)
        if f.max_confidence is not None:
            bounds.append(annotation.c.confidence <= f.max_confidence)
        where.append(has(*bounds))
    if f.min_boxes is not None:
        where.append(boxes() >= f.min_boxes)
    if f.max_boxes is not None:
        where.append(boxes() <= f.max_boxes)
    if f.origin is not None:
        where.append(has(func.lower(annotation.c.origin).like(f.origin.replace("*", "%").lower())))
    if f.flagged is not None:
        open_flag = (
            select(annotation_flag.c.id)
            .where(annotation_flag.c.image_id == image.c.id, annotation_flag.c.resolved_at.is_(None))
            .exists()
        )
        where.append(open_flag if f.flagged else not_(open_flag))
    if f.status is not None:
        where.append(repo._status_condition(f.status))
    if f.stage is not None:
        where.append(image.c.stage == f.stage)
    if f.queue is not None:
        from visiofirm.db.workflow import queue_condition

        where.append(queue_condition(f.queue))
    if f.attrs:
        defs_by_key: dict[str, list[AttributeDef]] = {}
        schemas_by_task = repo.class_schemas_by_task()
        if repo.scope is not None:
            schemas_by_task = {repo.scope.task_id: schemas_by_task.get(repo.scope.task_id, {})}
        for by_class in schemas_by_task.values():
            for schema in by_class.values():
                for defn in schema.attributes:
                    defs_by_key.setdefault(defn.key, []).append(defn)
        conds = _attr_conditions(annotation.c.attributes, f.attrs, defs_by_key, dialect)
        where.append(has(repo.in_scope(annotation), *conds))
    if f.search:
        filename = func.substr(image.c.path, len(str(repo.images_dir.resolve())) + 2)
        where.append(_like(func.lower(filename), f.search.lower()))
    if f.text:
        where.append(
            has(
                annotation.c.text.is_not(None),
                func.lower(annotation.c.text).like(f"%{_like_literal(f.text.lower())}%", escape="\\"),
            )
        )
    if f.split is not None:
        where.append(image.c.split == f.split)
    if f.columns:
        where.extend(column_conditions(repo, f.columns))
    if f.rules is not None:
        compiled = _compile_node(ctx, f.rules)
        if compiled is not None:
            where.append(compiled)
    return where


# ------------------------------------------------------------------- sorting
@dataclass(frozen=True, slots=True)
class SortSpec:
    """A resolved sort: its SQL expression, direction and how the cursor stores its value."""

    expression: ColumnElement[Any]
    descending: bool
    kind: Literal["id", "name", "value"]
    value_type: Literal["float", "str", "datetime", "int"] = "float"


def _scalar_prediction(repo: ProjectRepository, expr: ColumnElement[Any]) -> ColumnElement[Any]:
    return (
        select(expr)
        .where(
            annotation.c.image_id == image.c.id,
            repo.in_scope(annotation),
            annotation.c.confidence.is_not(None),
        )
        .scalar_subquery()
    )


def _column_sort(repo: ProjectRepository, order: str, descending: bool) -> SortSpec:
    key = order[4:] if order.startswith("col:") else order[5:]
    with connection() as conn:
        col = (
            conn.execute(
                select(project_column.c.id, project_column.c.format, project_column.c.sortable).where(
                    project_column.c.project_id == repo.project_id, project_column.c.key == key
                )
            )
            .mappings()
            .first()
        )
    if col is None:
        raise ValidationFailed("Unknown sort column", column=key)
    if not col["sortable"]:
        raise ValidationFailed("This column is not sortable", column=key)
    numeric = col["format"] in NUMERIC_COLUMNS | DATE_TYPES
    value_column = column_value.c.num if numeric else column_value.c.text
    expr = (
        select(value_column)
        .where(column_value.c.column_id == col["id"], column_value.c.image_id == image.c.id)
        .scalar_subquery()
    )
    return SortSpec(expr, descending, "value", "float" if numeric else "str")


def resolve_sort(repo: ProjectRepository, order: str) -> SortSpec:
    """Turn an order token into SQL; refuses unknown or unsortable orders."""
    if not order:
        raise ValidationFailed("Unknown sort order", order=order)
    descending = order.startswith("-")
    token = order[1:] if descending else order
    if token == "id":
        return SortSpec(image.c.id, descending, "id", "int")
    if token == "name":
        return SortSpec(image.c.path, descending, "name", "str")
    if order.startswith(("col:", "-col:", "col:-")):
        if order.startswith("col:-"):
            return _column_sort(repo, "col:" + order[5:], True)
        return _column_sort(repo, order, descending)
    if token == "updated":
        return SortSpec(image.c.updated_at, descending, "value", "datetime")
    if token in ("min_confidence", "confidence_min"):
        return SortSpec(
            _scalar_prediction(repo, func.min(annotation.c.confidence)), descending, "value", "float"
        )
    if token in ("max_confidence", "confidence_max", "confidence"):
        return SortSpec(
            _scalar_prediction(repo, func.max(annotation.c.confidence)), descending, "value", "float"
        )
    if token == "uncertainty":
        expr = func.avg(1 - func.abs(2 * annotation.c.confidence - 1))
        return SortSpec(_scalar_prediction(repo, expr), descending, "value", "float")
    if token == "agreement":
        return SortSpec(image.c.agreement, descending, "value", "float")
    if token == "agreement_ai":
        return SortSpec(image.c.agreement_ai, descending, "value", "float")
    if token == "objects":
        count = (
            select(func.count(annotation.c.id))
            .where(
                annotation.c.image_id == image.c.id,
                repo.in_scope(annotation),
                annotation.c.confidence.is_(None),
            )
            .scalar_subquery()
        )
        return SortSpec(count, descending, "value", "int")
    if token == "comments":
        count = (
            select(func.count(image_comment.c.id))
            .where(
                image_comment.c.image_id == image.c.id,
                image_comment.c.parent_id.is_(None),
                image_comment.c.resolved_at.is_(None),
            )
            .scalar_subquery()
        )
        return SortSpec(count, descending, "value", "int")
    raise ValidationFailed("Unknown sort order", order=order)


def cursor_value(row_value: Any, value_type: str) -> Any:
    """A sort value in JSON form, for the page cursor."""
    if row_value is None:
        return None
    if value_type == "datetime":
        from visiofirm.db.tables import as_utc

        return as_utc(row_value).isoformat() if isinstance(row_value, datetime) else str(row_value)
    if value_type == "int":
        return int(row_value)
    if value_type == "float":
        return float(row_value)
    return str(row_value)


def cursor_typed(value: Any, value_type: str) -> Any:
    """The inverse of :func:`cursor_value`."""
    if value is None:
        return None
    if value_type == "datetime":
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    if value_type == "int":
        return int(value)
    if value_type == "float":
        return float(value)
    return str(value)


__all__ = [
    "NUMERIC_COLUMNS",
    "SortSpec",
    "column_conditions",
    "conditions",
    "cursor_typed",
    "cursor_value",
    "parse_column_expression",
    "parse_filter_data",
    "parse_filter_param",
    "resolve_sort",
]
