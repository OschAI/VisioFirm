"""A filter rule with an empty list: nothing is one of none, and everything is none of them."""

from __future__ import annotations

import uuid

import pytest
from conftest import ensure_organisation
from pydantic import JsonValue

from visiofirm.core.fields import AttributeDef
from visiofirm.db.filters.attributes import HasAttribute
from visiofirm.db.filters.comparisons import Within
from visiofirm.db.filters.images import HasStatus
from visiofirm.db.filters.objects import HasClass, HasOrigin
from visiofirm.db.filters.stored_values import AsMoment, FieldIs, HasAny
from visiofirm.db.filters.tree import Rule, opposite
from visiofirm.db.records import ImageFilter
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.schema.document import ColumnDoc
from visiofirm.schemas.bulk import BulkRequest
from visiofirm.schemas.labels import ItemMetaPatch, ItemResponseSave, SchemaUpdate
from visiofirm.sdk._shared import bulk_body
from visiofirm.services.bulk import resolve_targets
from visiofirm.services.column_filters import parse_column_expression
from visiofirm.services.filter_rules import column_rules, image_rules
from visiofirm.services.filters import parse_filter_data
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses import metadata, storing

ALL = [0, 1, 2]
FIELDS = {"notes": "text", "mood": "choice", "people": "number", "seen": "date", "marks": "multi"}
CAR = {"key": "class", "value": "car"}  # the first image alone

# Every kind of rule that takes a list, with ``in`` and ``not_in``.
LISTED: dict[str, dict[str, JsonValue]] = {
    **{
        key: {"key": key}
        for key in ("class", "origin", "track", "confidence", "objects", "predictions", "annotator")
        + ("reviewer", "status", "stage", "split", "filename", "id", "size", "agreement", "comments", "tag")
    },
    "attribute": {"key": "attribute", "name": "colour"},
    "tag by name": {"key": "tag", "name": "marks"},
    "meta": {"key": "meta", "name": "site"},
    **{f"field {key}": {"key": "field", "name": key} for key in FIELDS},
}
# Those whose ``ne`` takes a list too.
NOT_EQUAL = ["class", "origin", "track", "annotator", "reviewer", "status", "stage", "split", "filename"]
NOT_EQUAL += ["tag", "tag by name", "field seen"]


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> ProjectRepository:
    """Three images: the first has a car, a prediction, metadata and answers, the second metadata alone."""
    folder = tmp_path_factory.mktemp("empty") / f"Empty{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    document = read_schema(made)
    fields: list[dict[str, JsonValue]] = [{"key": key, "type": kind} for key, kind in FIELDS.items()]
    fields[1]["options"] = ["good", "bad"]
    fields[4] |= {"options": ["blur", "glare"], "group": "Tags"}
    columns = [{"key": key, "name": key, "source": {"type": "field", "field": key}} for key in FIELDS]
    asked = document.model_copy(
        update={
            "fields": [AttributeDef.model_validate(field) for field in fields],
            "columns": [ColumnDoc.model_validate(column) for column in columns],
        }
    )
    apply_schema(made, SchemaUpdate(document=asked, confirm=True))
    made.classes.add(["car"])
    colour = AttributeDef.model_validate({"key": "colour", "type": "choice", "options": ["red", "blue"]})
    made.classes.set_schema("car", attributes=[colour], skeleton=None)
    made.images.add([(str(made.images.path(f"i{n}.png")), 64, 48) for n in ALL])
    first, second, _third = (record.image_id for record in made.images.all())
    box = BBox(1.0, 1.0, 5.0, 5.0)
    made.annotations.replace(
        first, [Annotation(kind=AnnotationKind.RECT, label="car", box=box)], user_id=None
    )
    made.predictions.put(
        {first: [Annotation(kind=AnnotationKind.RECT, label="car", box=box, confidence=0.5)]},
        origin="model:m",
    )
    for image_id in (first, second):
        metadata.patch_meta(made, image_id, ItemMetaPatch(meta={"site": "north"}))
    values = {"notes": "a", "mood": "good", "people": 3, "seen": "2026-01-05", "marks": ["blur"]}
    storing.save_response(made, first, ItemResponseSave(values=values), user_id=None)
    return made


def _positions(repo: ProjectRepository, rules: Rule | None, columns: tuple[Rule, ...] = ()) -> list[int]:
    ids = [record.image_id for record in repo.images.all()]
    return sorted(ids.index(found) for found in repo.browser.ids(ImageFilter(rules=rules, columns=columns)))


def _found(repo: ProjectRepository, tree: JsonValue) -> list[int]:
    return _positions(repo, image_rules(repo, parse_filter_data(tree)))


def _check(repo: ProjectRepository, rule: dict[str, JsonValue], *, everything: bool) -> None:
    """Bare, and in groups, where a rule that asked nothing would leave the others to decide."""
    others = [1, 2]
    assert _found(repo, rule) == (ALL if everything else [])
    assert _found(repo, {"or": [rule, CAR]}) == (ALL if everything else [0])
    assert _found(repo, {"and": [rule, CAR]}) == ([0] if everything else [])
    assert _found(repo, {"not": [rule]}) == ([] if everything else ALL)
    assert _found(repo, {"not": [rule, CAR]}) == (others if everything else ALL)


@pytest.mark.parametrize("name", LISTED)
def test_nothing_is_one_of_none_and_everything_is_none_of_them(repo: ProjectRepository, name: str) -> None:
    _check(repo, {**LISTED[name], "op": "in", "value": []}, everything=False)
    _check(repo, {**LISTED[name], "op": "not_in", "value": []}, everything=True)


@pytest.mark.parametrize("name", NOT_EQUAL)
def test_equal_and_not_equal_say_the_same_where_they_take_a_list(repo: ProjectRepository, name: str) -> None:
    _check(repo, {**LISTED[name], "op": "eq", "value": []}, everything=False)
    _check(repo, {**LISTED[name], "op": "ne", "value": []}, everything=True)


@pytest.mark.parametrize("key", FIELDS)
def test_a_custom_column_too_in_a_rule_and_as_a_parameter(repo: ProjectRepository, key: str) -> None:
    for spelt in ({"key": "col", "column": key, "op": "in"}, {"key": f"col.{key}__in"}):
        _check(repo, {**spelt, "value": []}, everything=False)
    _check(repo, {"key": "col", "column": key, "op": "ne", "value": []}, everything=True)
    _check(repo, {"key": f"col.{key}__ne", "value": []}, everything=True)
    with pytest.raises(ValidationFailed, match="Unknown column filter"):
        _found(repo, {"key": "col", "column": "none", "op": "in", "value": []})
    assert _positions(repo, None, column_rules(repo, [parse_column_expression(f"col.{key}__in=")])) == []


@pytest.mark.parametrize(
    "rule",
    [
        HasClass(()),
        HasOrigin(()),
        HasOrigin((), literal=True),
        HasStatus(()),
        HasAttribute("colour", (), ()),
        FieldIs("marks", HasAny(())),
        FieldIs("seen", AsMoment(Within(()))),
    ],
)
def test_the_database_layer_reads_an_empty_list_the_same_way(repo: ProjectRepository, rule: Rule) -> None:
    assert _positions(repo, rule) == []
    assert _positions(repo, opposite(rule)) == ALL


# ---------------------------------------------------------------- bulk actions
@pytest.mark.parametrize("name", LISTED)
def test_a_bulk_action_on_an_empty_list_has_no_images(repo: ProjectRepository, name: str) -> None:
    """The API and the assistant read this body, and the command line sends what the SDK makes."""
    rule: dict[str, JsonValue] = {**LISTED[name], "op": "in", "value": []}
    for body in (
        {"action": "delete", "filter": rule},
        {"action": "delete", "filter": {"op": "and", "rules": [rule]}},
        bulk_body("delete", filter_spec=rule),
    ):
        request = BulkRequest.model_validate(body)
        # As the job reads it, too.
        for asked in (
            request,
            BulkRequest.model_validate(request.model_dump(mode="json", exclude_none=True)),
        ):
            assert resolve_targets(repo, asked) == []
    for body in ({"action": "delete", "images": []}, bulk_body("delete", images=[])):
        assert resolve_targets(repo, BulkRequest.model_validate(body)) == []
