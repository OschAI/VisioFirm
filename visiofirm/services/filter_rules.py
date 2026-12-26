"""A person's filter, checked rule by rule and turned into the rules of :mod:`visiofirm.db.filters`.

Each kind of rule has a function in :data:`_KINDS`. It is given an operator that its key takes
(:mod:`visiofirm.services.filter_operators`), never ``ne`` or ``not_in``, which :func:`_rule` makes the
opposite of ``eq`` and ``in``. It refuses what the project does not have and values that
do not fit, and answers with a rule that holds only what the database needs.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import get_args

from pydantic import JsonValue

from visiofirm.core.days import zone
from visiofirm.core.fields import DATE_TYPES, AttributeDef
from visiofirm.core.fields.kinds import BOOL_TYPES, NUMBER_TYPES
from visiofirm.db.columns.items import ItemKind
from visiofirm.db.field_conditions import fits
from visiofirm.db.filters.attributes import HasAttribute
from visiofirm.db.filters.comparisons import Between, Compare, Contains, NumberTest, OneOf, Present
from visiofirm.db.filters.images import (
    Agreement,
    FileName,
    HasOpenFlag,
    HasStatus,
    ImageSize,
    InSplit,
    InStage,
    IsImage,
    OpenComments,
    ReviewedBy,
    SimilarImages,
    UpdatedAt,
)
from visiofirm.db.filters.objects import (
    AnnotatedBy,
    HasClass,
    HasOrigin,
    HasPrediction,
    HasText,
    IsOnTrack,
    ObjectCount,
)
from visiofirm.db.filters.stored_values import (
    AsMoment,
    AsNumber,
    AsText,
    FieldIs,
    HasAny,
    IsBool,
    MetaIs,
    ValueTest,
)
from visiofirm.db.filters.tree import Nothing, Rule, RuleGroup, opposite
from visiofirm.db.records import ImageStatusName
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Stage
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.filters import FilterNode, FilterRule
from visiofirm.services.column_filters import ColumnFilter, column_rule, column_rule_of, with_column
from visiofirm.services.filter_lookups import Lookups
from visiofirm.services.filter_operands import (
    as_bool,
    as_list,
    as_moment,
    as_text,
    as_texts,
    comparison_of,
    moment_test,
    number_test,
    text_test,
)
from visiofirm.services.filter_operators import field_operator_of, operator_of
from visiofirm.services.similar_images import similar_images

_STATUSES: dict[str, ImageStatusName] = {name: name for name in get_args(ImageStatusName)}
_STAGES: tuple[str, ...] = get_args(Stage)


def image_rules(repo: ProjectRepository, node: FilterNode) -> Rule:
    """The rules a filter tree asks of the project's images; refuses a tree that is wrong anywhere."""
    return _rule(Lookups(repo), node)


def column_rules(
    repo: ProjectRepository, filters: Sequence[ColumnFilter], items: ItemKind = "image"
) -> tuple[Rule, ...]:
    """The rules that ``col.<key>`` parameters ask of the project's images, or of its videos."""
    find = Lookups(repo, items)
    return tuple(column_rule(find, *each) for each in filters)


def _rule(find: Lookups, node: FilterNode) -> Rule:
    if not isinstance(node, FilterRule):
        if node.op == "not" and not _asks(node):
            raise ValidationFailed(
                "A not group needs a rule: without one it would take every image", op="not"
            )
        return RuleGroup(node.op, tuple(_rule(find, each) for each in node.rules))
    if node.key.startswith("col."):
        node = with_column(node)
    kind = _KINDS.get(node.key)
    if kind is None:
        raise ValidationFailed("Unknown filter key", key=node.key)
    _check_operator(find, node)
    found = kind(find, _positive(node))
    if node.value == [] and kind is not _similarity:
        found = Nothing()  # is one of none
    return opposite(found) if node.op in ("ne", "not_in") else found


def _check_operator(find: Lookups, rule: FilterRule) -> None:
    operator_of(rule.key, rule.op)
    if rule.key == "field":
        defn = _item_field(find, rule)
        field_operator_of(defn.key, defn.type, rule.op)


def _positive(rule: FilterRule) -> FilterRule:
    """What a rule with ``ne`` or ``not_in`` denies: it lets through exactly what this one does not."""
    if rule.op == "ne":
        return rule.model_copy(update={"op": "eq"})
    return rule.model_copy(update={"op": "in"}) if rule.op == "not_in" else rule


def _asks(node: FilterNode) -> bool:
    """Whether there is a rule in it: groups may hold nothing but empty groups."""
    return isinstance(node, FilterRule) or any(_asks(each) for each in node.rules)


def _wanted(rule: FilterRule) -> bool:
    """For ``exists``: whether the rule asks for what has one, or for what has none."""
    return as_bool(rule.value, key=rule.key)


def _either(wanted: bool, found: Rule) -> Rule:
    return found if wanted else opposite(found)


def _texts(rule: FilterRule) -> tuple[str, ...]:
    return as_texts(rule.value, key=rule.key)


# --------------------------------------------------------------------- objects
def _class(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "exists":
        return _either(_wanted(rule), HasClass(None, find.task_id(rule.task)))
    return HasClass(_texts(rule), find.task_id(rule.task))


def _attribute(find: Lookups, rule: FilterRule) -> Rule:
    if not rule.name:
        raise ValidationFailed("An attribute rule names the attribute in name", key=rule.key)
    task_id = find.task_id(rule.task)
    defined = find.attributes(task_id, rule.class_name)
    if rule.name not in defined:
        raise ValidationFailed("Unknown attribute filter", attribute=rule.name, known=sorted(defined))
    definitions = tuple(defined[rule.name])

    def having(texts: tuple[str, ...] | None) -> Rule:
        return HasAttribute(rule.name or "", texts, definitions, rule.class_name, task_id)

    if rule.op == "exists":
        return _either(_wanted(rule), having(None))
    if rule.op != "in":
        return having((as_text(rule.value, key=rule.key),))
    texts = tuple(text for text in _texts(rule) if any(fits(defn, text) for defn in definitions))
    if not texts and rule.value != []:
        raise ValidationFailed("The value does not fit the attribute's type", attribute=rule.name)
    return having(texts)


def _origin(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "exists":
        return _either(_wanted(rule), HasOrigin(None, find.task_id(rule.task)))
    return HasOrigin(_texts(rule), find.task_id(rule.task), literal=rule.op == "contains")


def _text(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "exists":
        return _either(_wanted(rule), HasText(Present(), find.task_id(rule.task)))
    if rule.op == "contains":
        return HasText(Contains(as_text(rule.value, key=rule.key)), find.task_id(rule.task))
    text = as_text(rule.value, key=rule.key)
    return HasText(Compare("eq", text), find.task_id(rule.task))


def _track(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "exists":
        return _either(_wanted(rule), IsOnTrack(None, find.task_id(rule.task)))
    return IsOnTrack(_texts(rule), find.task_id(rule.task))


def _confidence(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "exists":
        return _either(_wanted(rule), HasPrediction(None, find.task_id(rule.task)))
    return HasPrediction(number_test(rule), find.task_id(rule.task))


def _how_many(rule: FilterRule) -> NumberTest:
    return Compare("gt", 0) if rule.op == "exists" else number_test(rule)


def _counted(rule: FilterRule, found: Rule) -> Rule:
    return _either(_wanted(rule), found) if rule.op == "exists" else found


def _objects(find: Lookups, rule: FilterRule) -> Rule:
    return _counted(rule, ObjectCount(_how_many(rule)))


def _predictions(find: Lookups, rule: FilterRule) -> Rule:
    return _counted(rule, ObjectCount(_how_many(rule), predictions=True))


def _annotator(find: Lookups, rule: FilterRule) -> Rule:
    return AnnotatedBy(find.user_ids(as_list(rule.value, key=rule.key)))


# ---------------------------------------------------------- fields and metadata
def _item_field(find: Lookups, rule: FilterRule) -> AttributeDef:
    if not rule.name:
        raise ValidationFailed("A field rule names the item field in name", key=rule.key)
    defn = find.fields.get(rule.name)
    if defn is None:
        raise ValidationFailed("Unknown item field", field=rule.name, known=sorted(find.fields))
    return defn


def _field(find: Lookups, rule: FilterRule) -> Rule:
    defn = _item_field(find, rule)
    if rule.op == "exists":
        return _either(_wanted(rule), FieldIs(defn.key, Present()))
    return FieldIs(defn.key, _field_test(defn, rule))


def _tag(find: Lookups, rule: FilterRule) -> Rule:
    """The fields of the group Tags, or the one named: a tag is found in any of them."""
    chosen = _tag_fields(find.fields, rule.name)
    if rule.op == "exists":
        return _either(_wanted(rule), RuleGroup("or", tuple(FieldIs(defn.key, Present()) for defn in chosen)))
    asked = rule.model_copy(update={"op": "eq"}) if rule.op == "in" else rule
    for defn in chosen:
        field_operator_of(defn.key, defn.type, asked.op)
    found = [
        FieldIs(defn.key, _field_test(defn, asked.model_copy(update={"value": value})))
        for defn in chosen
        for value in as_list(rule.value, key=rule.key)
    ]
    return RuleGroup("or", tuple(found))


def _tag_fields(fields: dict[str, AttributeDef], name: str | None) -> list[AttributeDef]:
    if name:
        if name not in fields:
            raise ValidationFailed("Unknown item field", field=name, known=sorted(fields))
        return [fields[name]]
    grouped = [defn for defn in fields.values() if (defn.group or "").lower() == "tags"]
    chosen = grouped or [defn for defn in fields.values() if defn.key in ("tags", "tag")]
    if not chosen:
        raise ValidationFailed(
            "This project has no tag fields: add a choice or multi field in the group Tags", tag_fields=[]
        )
    return chosen


def _field_test(defn: AttributeDef, rule: FilterRule) -> ValueTest:
    """The test of a rule on a value of this field's type, with an operator it takes."""
    if defn.type == "multi":
        if rule.op == "in":
            return HasAny(tuple(as_text(each, key=defn.key) for each in as_list(rule.value, key=rule.key)))
        return HasAny((as_text(rule.value, key=defn.key),))
    if defn.type in BOOL_TYPES:
        return IsBool(as_bool(rule.value, key=rule.key))
    if rule.op == "has":
        rule = rule.model_copy(update={"op": "eq"})
    if defn.type in DATE_TYPES and rule.op != "contains":
        return AsMoment(moment_test(rule))
    return AsNumber(number_test(rule)) if defn.type in NUMBER_TYPES else AsText(text_test(rule))


def _meta(find: Lookups, rule: FilterRule) -> Rule:
    if not rule.name:
        raise ValidationFailed("A metadata rule names the key in name", key=rule.key)
    if rule.op == "exists":
        return _either(_wanted(rule), MetaIs(rule.name, Present()))
    return MetaIs(rule.name, _meta_test(rule))


def _meta_test(rule: FilterRule) -> ValueTest:
    """Metadata has no definition: the rule's value says what type is compared."""
    if isinstance(rule.value, bool) and rule.op == "eq":
        return IsBool(rule.value)
    values = rule.value if isinstance(rule.value, list) else [rule.value]
    if values and all(map(_is_number, values)) and rule.op != "contains":
        return AsNumber(number_test(rule))
    return AsText(text_test(rule))


def _is_number(value: JsonValue) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ------------------------------------------------------------------- the image
def _id(find: Lookups, rule: FilterRule) -> Rule:
    return IsImage(number_test(rule))


def _filename(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "contains":
        return FileName(Contains(as_text(rule.value, key=rule.key)))
    if rule.op == "exists":
        return _either(_wanted(rule), FileName(Present()))
    return FileName(OneOf(_texts(rule)))


def _size(find: Lookups, rule: FilterRule) -> Rule:
    return ImageSize(rule.dimension or "area", number_test(rule))


def _updated(find: Lookups, rule: FilterRule) -> Rule:
    tz = zone(rule.tz)
    if rule.op == "exists":
        return _either(_wanted(rule), UpdatedAt(Present()))
    if rule.op == "between":
        first, last = _between_dates(rule)
        return UpdatedAt(Between(as_moment(first, tz), as_moment(last, tz, end=True)))
    moment = as_moment(rule.value, tz, end=rule.op in ("gt", "lte"))
    return UpdatedAt(Compare(comparison_of(rule), moment))


def _between_dates(rule: FilterRule) -> tuple[JsonValue, JsonValue]:
    if isinstance(rule.value, list) and len(rule.value) == 2:
        return rule.value[0], rule.value[1]
    if isinstance(rule.value, dict):
        return rule.value.get("from"), rule.value.get("to")
    raise ValidationFailed("updated between takes [from, to]", key=rule.key)


def _split(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "exists":
        return _either(_wanted(rule), InSplit(None))
    return InSplit(_texts(rule))


def _similarity(find: Lookups, rule: FilterRule) -> Rule:
    return SimilarImages(similar_images(find.repo, rule))


# ---------------------------------------------------------------- the workflow
def _status(find: Lookups, rule: FilterRule) -> Rule:
    names = _texts(rule)
    for name in names:
        if name not in _STATUSES:
            raise ValidationFailed("status is done, pre_annotated or unannotated", value=name)
    return HasStatus(tuple(_STATUSES[name] for name in names))


def _stage(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "exists":
        return _either(_wanted(rule), InStage(None))
    stages = _texts(rule)
    for stage in stages:
        if stage not in _STAGES:
            raise ValidationFailed("Unknown workflow stage", stage=stage, known=list(_STAGES))
    return InStage(stages)


def _reviewer(find: Lookups, rule: FilterRule) -> Rule:
    if rule.op == "exists":
        return _either(_wanted(rule), ReviewedBy(None))
    return ReviewedBy(find.user_ids(as_list(rule.value, key=rule.key)))


def _agreement(find: Lookups, rule: FilterRule) -> Rule:
    with_model = rule.target == "agreement_ai"
    if rule.op == "exists":
        return _either(_wanted(rule), Agreement(None, with_model))
    return Agreement(number_test(rule), with_model)


def _comments(find: Lookups, rule: FilterRule) -> Rule:
    kind = None if rule.kind == "any" else rule.kind
    return _counted(rule, OpenComments(_how_many(rule), kind))


def _flagged(find: Lookups, rule: FilterRule) -> Rule:
    return _either(_wanted(rule), HasOpenFlag())


# What each key of a rule filters on.
_KINDS: dict[str, Callable[[Lookups, FilterRule], Rule]] = {
    "class": _class,
    "attribute": _attribute,
    "tag": _tag,
    "field": _field,
    "meta": _meta,
    "col": column_rule_of,
    "annotator": _annotator,
    "reviewer": _reviewer,
    "status": _status,
    "stage": _stage,
    "confidence": _confidence,
    "agreement": _agreement,
    "comments": _comments,
    "size": _size,
    "origin": _origin,
    "updated": _updated,
    "similarity": _similarity,
    "text": _text,
    "filename": _filename,
    "id": _id,
    "objects": _objects,
    "predictions": _predictions,
    "flagged": _flagged,
    "split": _split,
    "track": _track,
}
