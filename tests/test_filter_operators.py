"""Every key of a filter rule with every operator: what it finds among four images, or that it is refused."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest
from conftest import ensure_organisation
from filter_cases import ALL, ANA, ANSWERS, BEN, BY_TYPE, CASES, FIELDS, Expected
from pydantic import JsonValue
from sqlalchemy import insert, select, update

from visiofirm.accounts.user import create_user
from visiofirm.agent.tools.images import FILTER_TREE
from visiofirm.core.fields import AttributeDef
from visiofirm.db.engine import transaction
from visiofirm.db.records import ImageFilter
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation, annotation_flag, image, image_comment, video_track
from visiofirm.db.users import get_account_store
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.schema.document import ColumnDoc
from visiofirm.schemas.bulk import BulkRequest
from visiofirm.schemas.filters import FilterOp
from visiofirm.schemas.labels import ItemMetaPatch, ItemResponseSave, SchemaUpdate
from visiofirm.services import filter_rules
from visiofirm.services.bulk import resolve_targets
from visiofirm.services.column_filters import parse_column_expression
from visiofirm.services.filter_operators import OPERATORS, field_operators, listed
from visiofirm.services.filter_rules import column_rules, image_rules
from visiofirm.services.filters import parse_filter_data
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses import metadata, storing

RANGES = ("gte", "gt", "lte", "lt")


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> ProjectRepository:
    folder = tmp_path_factory.mktemp("operators") / f"Operators{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    people = [_person(name) for name in (ANA, BEN)]
    asked = read_schema(made).model_copy(
        update={
            "fields": [AttributeDef.model_validate({"key": key, **field}) for key, field in FIELDS.items()],
            "columns": [
                ColumnDoc.model_validate({"key": key, "name": key, "source": {"type": "field", "field": key}})
                for key in FIELDS
            ],
        }
    )
    apply_schema(made, SchemaUpdate(document=asked, confirm=True))
    made.classes.add(["car", "bus", "van"])
    colour = AttributeDef.model_validate({"key": "colour", "type": "choice", "options": ["red", "blue"]})
    made.classes.set_schema("car", attributes=[colour], skeleton=None)
    made.images.add([(str(made.images.path(f"i{n}.png")), 10 * (n + 1), 5) for n in ALL])
    _draw(made, people)
    for n, values in enumerate(ANSWERS):
        image_id = made.images.all()[n].image_id
        metadata.patch_meta(made, image_id, ItemMetaPatch(meta={"level": n + 1}))
        storing.save_response(made, image_id, ItemResponseSave(values=values), user_id=None)
    _write_rows(made, people)
    return made


def _person(name: str) -> int:
    create_user(name, "Operators", name, f"{name}@test.local", "pw")
    found = get_account_store().by_name(name)
    assert found is not None
    return found.id


def _draw(repo: ProjectRepository, people: list[int]) -> None:
    def rect(label: str, **more: object) -> Annotation:
        return Annotation(kind=AnnotationKind.RECT, label=label, box=BBox(1.0, 1.0, 3.0, 3.0), **more)

    ids = [record.image_id for record in repo.images.all()]
    first = rect("car", attributes='{"colour": "red"}', text="STOP here")
    second = rect("car", attributes='{"colour": "blue"}', text="stop")
    repo.annotations.replace(ids[0], [first], user_id=people[0])
    repo.annotations.replace(ids[1], [second, rect("bus")], user_id=people[1])
    for image_id, confidences, model in (
        (ids[0], [0.5], "a"),
        (ids[1], [0.9], "b"),
        (ids[2], [0.5, 0.9], "b"),
    ):
        found = [rect("van", confidence=confidence) for confidence in confidences]
        repo.predictions.put({image_id: found}, origin=f"model:{model}")


def _write_rows(repo: ProjectRepository, people: list[int]) -> None:
    """What only a team's work, a video or time writes."""
    first, second, third, fourth = (record.image_id for record in repo.images.all())
    noon = datetime(2026, 1, 5, 12, tzinfo=UTC)
    rows = {
        first: {"split": "train", "stage": "submitted", "agreement": 0.5, "updated_at": noon}
        | {"reviewed_at": None, "reviewed_by": None},
        second: {"split": "val", "stage": "done", "agreement": 0.75, "updated_at": noon.replace(day=10)}
        | {"reviewed_at": noon, "reviewed_by": people[0]},
        third: {"updated_at": None, "stage": "new"},
        fourth: {"updated_at": None, "stage": "new"},
    }
    video = repo.videos.add(
        VideoRecord(0, path="v.mp4", name="v.mp4", duration=1.0, fps=5.0, frame_count=5, width=64, height=48)
    )
    with transaction() as conn:
        for image_id, values in rows.items():
            conn.execute(update(image).where(image.c.id == image_id).values(**values))
        for image_id, label in ((first, "lorry"), (second, "tram")):
            conn.execute(insert(video_track).values(video_id=video, label=label))
            track = (
                conn.execute(select(video_track.c.id).where(video_track.c.label == label)).scalars().all()[-1]
            )
            drawn = (annotation.c.image_id == image_id) & annotation.c.confidence.is_(None)
            conn.execute(update(annotation).where(drawn).values(track_id=track))
        for image_id in (first, second, second):
            conn.execute(insert(image_comment).values(image_id=image_id, author_id=people[0], body="Look"))
        for image_id, resolved in ((first, None), (second, noon)):
            conn.execute(
                insert(annotation_flag).values(
                    project_id=repo.project_id, image_id=image_id, reason="odd", resolved_at=resolved
                )
            )


@pytest.fixture(autouse=True)
def _the_third_image_is_alike(repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch) -> None:
    alike = ((repo.images.all()[2].image_id, 0.9),)
    monkeypatch.setattr(filter_rules, "similar_images", lambda repo, rule: alike)


def _positions(repo: ProjectRepository, filters: ImageFilter) -> list[int]:
    ids = [record.image_id for record in repo.images.all()]
    return sorted(ids.index(found) for found in repo.browser.ids(filters))


def _found(repo: ProjectRepository, tree: JsonValue) -> list[int]:
    return _positions(repo, ImageFilter(rules=image_rules(repo, parse_filter_data(tree))))


def _given(repo: ProjectRepository, rule: dict[str, JsonValue], value: JsonValue) -> JsonValue:
    if rule["key"] != "id":
        return value
    ids: list[JsonValue] = [record.image_id for record in repo.images.all()]
    return [ids[each] for each in value] if isinstance(value, list) else ids[value]


def _check(
    repo: ProjectRepository,
    rule: dict[str, JsonValue],
    op: FilterOp,
    expected: Expected,
    takes: tuple[str, ...],
) -> None:
    if op not in takes:
        assert op not in expected
        for tree in ({**rule, "op": op, "value": "1"}, {"or": [{"not": [{**rule, "op": op, "value": []}]}]}):
            with pytest.raises(ValidationFailed) as refused:
                _found(repo, tree)
            assert f"does not filter with {op}. It takes {listed(takes)}." in str(refused.value)
        return
    for value, positions in expected[op]:
        asked = {**rule, "op": op, "value": _given(repo, rule, value)}
        assert _found(repo, asked) == positions, value
        others = [n for n in ALL if n not in positions]
        assert _found(repo, {"not": [asked]}) == others, value


@pytest.mark.parametrize("op", get_args(FilterOp))
@pytest.mark.parametrize("key", OPERATORS)
def test_an_operator_finds_what_it_says_or_is_refused(
    repo: ProjectRepository, key: str, op: FilterOp
) -> None:
    rule, expected = CASES[key]
    if key == "col" and op in RANGES:
        pytest.skip("a column of numbers, below")
    _check(repo, rule, op, expected, OPERATORS[key])


@pytest.mark.parametrize(
    ("asked", "positions"),
    [
        ("model:yolo", [0, 1]),
        ("model:YOLO*", [0, 1]),
        ("yolo26n", [1]),
        ("model:*@1a2b", [2]),
        ("model:my_best", [2]),
        ("model:m__best", []),
    ],
)
def test_an_origin_is_found_by_a_part_of_it(
    repo: ProjectRepository, asked: str, positions: list[int]
) -> None:
    """What a YOLO weight of before 2.0 suggested is stored as ``model:yolo``, and since then by its weight."""
    ids = [record.image_id for record in repo.images.all()]
    for image_id, origin in zip(ids, ("yolo", "yolo26n.pt", "my_best.pt@1a2b3c4d"), strict=False):
        found = {image_id: [Annotation("van", AnnotationKind.RECT, box=BBox(1, 1, 5, 5), confidence=0.5)]}
        repo.predictions.put(found, origin=f"model:{origin}", replace=True)
    assert _positions(repo, ImageFilter(origin=asked)) == positions
    for op in ("eq", "has"):
        assert _found(repo, {"key": "origin", "op": op, "value": asked}) == positions
    others = [n for n in ALL if n not in positions]
    assert _found(repo, {"key": "origin", "op": "ne", "value": asked}) == others


@pytest.mark.parametrize("op", get_args(FilterOp))
@pytest.mark.parametrize("name", BY_TYPE)
def test_a_field_takes_the_operators_of_its_type(repo: ProjectRepository, name: str, op: FilterOp) -> None:
    takes = field_operators(AttributeDef.model_validate({"key": name, **FIELDS[name]}).type)
    _check(repo, {"key": "field", "name": name}, op, BY_TYPE[name], takes)


@pytest.mark.parametrize("op", get_args(FilterOp))
@pytest.mark.parametrize("name", ["people", "seen"])
def test_a_column_of_numbers_or_dates_finds_what_the_field_does(
    repo: ProjectRepository, name: str, op: FilterOp
) -> None:
    expected = {**BY_TYPE[name], "contains": [("2026-01-1" if name == "seen" else "5", [1])]}
    if op in OPERATORS["col"]:
        _check(repo, {"key": "col", "column": name}, op, expected, OPERATORS["col"])


def test_a_yes_or_no_column_reads_true_in_a_list_too(repo: ProjectRepository) -> None:
    for value in (True, [True], "1", ["1"]):
        assert _found(repo, {"key": "col", "column": "night", "op": "in", "value": value}) == [0]
    assert _found(repo, {"key": "col", "column": "night", "op": "in", "value": [True, False]}) == [0, 1]


@pytest.mark.parametrize("value", ["nan", "inf", "-Infinity", "1e999", float("nan"), float("inf"), 10**400])
def test_what_is_no_finite_number_is_refused(repo: ProjectRepository, value: JsonValue) -> None:
    rules: list[dict[str, JsonValue]] = [CASES[key][0] for key in ("id", "size", "confidence", "agreement")]
    rules += [CASES["comments"][0], CASES["objects"][0], {"key": "field", "name": "people"}]
    rules += [{"key": "col", "column": "people"}]
    for rule in rules:
        for op, asked in (("gte", value), ("ne", value), ("in", [1, value]), ("between", [0, value])):
            if op in OPERATORS[str(rule["key"])]:
                with pytest.raises(ValidationFailed):
                    pytest.fail(f"{rule} {op}: {_found(repo, {**rule, 'op': op, 'value': asked})}")


# ------------------------------------------------------------ columns, spelt as parameters
@pytest.mark.parametrize(
    ("expression", "positions"),
    [
        ("col.mood=good,bad", [0]),
        ("col.mood__in=good, bad", [0]),
        ("col.mood__in=good, x", [0]),
        ("col.mood__ne=good, x", [0, 2, 3]),
        ("col.mood__has=x", [1]),
        ("col.mood__contains=good, x", [1]),
        ("col.people__in=3,5", [0, 1]),
        ("col.seen=2026-01-05,2026-01-10", [0, 1]),
        ("col.seen__ne=2026-01-05,2026-01-10", [2, 3]),
        ("col.mood__exists=1", [0, 1]),
        ("col.mood__exists=0", [2, 3]),
        ("col.mood__exists=", [2, 3]),
    ],
)
def test_a_parameter_is_split_at_its_commas(
    repo: ProjectRepository, expression: str, positions: list[int]
) -> None:
    rules = column_rules(repo, [parse_column_expression(expression)])
    assert _positions(repo, ImageFilter(columns=rules)) == positions


def test_a_column_rule_reads_its_operator_from_its_key(repo: ProjectRepository) -> None:
    assert _found(repo, {"key": "col.mood__in", "value": ["good, x"]}) == [1]
    assert _found(repo, {"key": "col.mood", "op": "ne", "value": ["good", "bad"]}) == [1, 2, 3]
    assert _found(repo, {"key": "col.mood__exists"}) == [0, 1]
    for wrong in ("near", "between"):
        for ask in (
            lambda op: _found(repo, {"key": f"col.mood__{op}", "value": "x"}),
            lambda op: parse_column_expression(f"col.mood__{op}=x"),
        ):
            with pytest.raises(ValidationFailed, match=f"col does not filter with {wrong}. It takes eq, ne"):
                ask(wrong)


def test_a_column_rule_without_a_value_is_refused(repo: ProjectRepository) -> None:
    """``ne`` nothing was every image."""
    for op in ("eq", "ne", "in", "contains", "gte", "has"):
        with pytest.raises(ValidationFailed, match="needs a"):
            _found(repo, {"key": "col", "column": "mood", "op": op})


# ------------------------------------------------------------------------- groups
@pytest.mark.parametrize(
    "tree",
    [
        {"not": []},
        {"not": [{"and": []}]},
        {"not": [{"or": [{"and": []}, []]}]},
        {"and": [{"key": "class", "value": "car"}, {"not": []}]},
        {"op": "not"},
    ],
)
def test_a_not_without_rules_is_refused(repo: ProjectRepository, tree: JsonValue) -> None:
    if tree == {"op": "not"}:
        tree = {"op": "not", "rules": []}
    with pytest.raises(ValidationFailed, match="A not group needs a rule"):
        _found(repo, tree)
    with pytest.raises(ValidationFailed, match="A not group needs a rule"):
        resolve_targets(repo, BulkRequest.model_validate({"action": "delete", "filter": _spelt_out(tree)}))


def _spelt_out(tree: JsonValue) -> JsonValue:
    """The body of a request, whose groups have their long form."""
    return parse_filter_data(tree).model_dump(mode="json", exclude_none=True)


def test_and_and_or_without_rules_filter_nothing(repo: ProjectRepository) -> None:
    for tree in ({"and": []}, {"or": []}, [], {"or": [{"and": []}]}):
        assert _found(repo, tree) == ALL
    assert _found(repo, {"not": [{"and": []}, {"key": "class", "value": "car"}]}) == [2, 3]


def _every_rule() -> Iterator[tuple[dict[str, JsonValue], FilterOp, JsonValue]]:
    by_type = [({"key": "field", "name": name}, expected) for name, expected in BY_TYPE.items()]
    for rule, expected in [*CASES.values(), *by_type]:
        yield from ((rule, op, value) for op, asked in expected.items() for value, _positions in asked)


def test_a_rule_and_its_opposite_share_all_images_between_them(repo: ProjectRepository) -> None:
    opposites = {"eq": "ne", "ne": "eq", "in": "not_in", "not_in": "in"}
    for rule, op, value in _every_rule():
        given = _given(repo, rule, value)
        asked = {**rule, "op": op, "value": given}
        found = _found(repo, asked)
        denials: list[JsonValue] = [{"not": [asked]}, {"not": [{"or": [asked]}]}]
        if opposites.get(op) in OPERATORS[str(rule["key"])] and rule.get("name") != "night":
            denials.append({**asked, "op": opposites[op]})
        for denied in denials:
            assert sorted(found + _found(repo, denied)) == ALL, denied
        assert _found(repo, {"not": [{"not": [asked]}]}) == found, asked


# ----------------------------------------------------------------- what is documented
def test_every_key_is_in_the_guide_and_in_the_assistants_description() -> None:
    guide = (Path(__file__).parent.parent / "docs" / "guides" / "image-browser.md").read_text(
        encoding="utf-8"
    )
    rows = {
        cells[1].strip().strip("`"): cells[2].replace("`", "").split()
        for line in guide.splitlines()
        if line.startswith("| `") and len(cells := line.split("|")) == 5
    }
    for key, operators in OPERATORS.items():
        assert rows[key] == list(operators), key
    assert set(OPERATORS) == set(filter_rules._KINDS)
    for key in OPERATORS:
        assert key in FILTER_TREE["description"]
