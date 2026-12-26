"""What keeps a change of the label schema right, each noticed here when it is taken out."""

from __future__ import annotations

import json
import uuid

import pytest
from conftest import ensure_organisation
from in_between import between, tried
from sqlalchemy import select

from visiofirm.accounts.user import User
from visiofirm.agent.tools import ToolContext
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.schema import add_field, delete_field
from visiofirm.config import get_settings
from visiofirm.core.fields import AttributeDef
from visiofirm.db import scope
from visiofirm.db.columns.definitions import list_columns
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import column_value, project_schema
from visiofirm.db.users import get_account_store
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.errors import PreconditionFailed, ValidationFailed
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import ItemResponseSave, SchemaUpdate
from visiofirm.services.etags import check_tag
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses.answers import get_response
from visiofirm.services.responses.storing import save_response


def _project(kind: SetupType) -> ProjectRepository:
    folder = get_settings().projects_dir / f"Guards{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.classes.add(["car", "bus"])
    return made


@pytest.fixture
def repo() -> ProjectRepository:
    return _project(SetupType.BOUNDING_BOX)


@pytest.fixture
def assistant() -> ToolContext:
    ensure_organisation()
    [owner, *_others] = get_account_store().users()
    return ToolContext(user=User.of(owner))


def _change(repo: ProjectRepository, **parts: object) -> ProjectSchemaDocument:
    """Make the document another one in these parts."""
    raw = read_schema(repo).model_dump(mode="json") | parts
    return apply_schema(repo, SchemaUpdate(document=ProjectSchemaDocument.model_validate(raw))).document


SKY = {"key": "sky", "type": "select", "options": ["sun", "rain"]}
NOTE = {"key": "note", "type": "text"}


def _without_rain(repo: ProjectRepository) -> SchemaUpdate:
    document = read_schema(repo).model_copy(deep=True)
    document.fields[0].options.remove("rain")
    return SchemaUpdate(document=document, confirm=True, strategy="map")


# --------------------------------------------------------------- answers
def _item(repo: ProjectRepository) -> int:
    if repo.setup_type.media == "video":
        path = str(repo.videos_dir / "a.mp4")
        return repo.videos.add(VideoRecord(0, path, "a.mp4", 1.0, 5.0, 5, 64, 48))
    repo.images.add([(str(repo.images.path("i.png")), 64, 48)])
    [image] = repo.images.all()
    return image.image_id


@pytest.mark.parametrize("kind", [SetupType.BOUNDING_BOX, SetupType.VIDEO_DETECTION])
def test_an_answer_saved_while_answers_are_mapped_is_not_written_over(kind: SetupType) -> None:
    """Of a video on PostgreSQL only because the change holds the videos too; SQLite has one writer."""
    repo = _project(kind)
    _change(repo, fields=[SKY, NOTE])
    item = _item(repo)
    save_response(repo, item, ItemResponseSave(values={"sky": "rain"}))
    between(
        lambda: apply_schema(repo, _without_rain(repo)),
        "SELECT item_response.id, item_response.image_id",
        tried(lambda: save_response(repo, item, ItemResponseSave(values={"note": "wet"}))),
    )
    assert get_response(repo, item).values == {"note": "wet"}


@pytest.mark.parametrize("kind", [SetupType.BOUNDING_BOX, SetupType.VIDEO_DETECTION])
def test_an_answer_is_checked_against_the_schema_it_is_stored_under(kind: SetupType) -> None:
    """An option taken away between the check and the save is not stored any more."""
    repo = _project(kind)
    _change(repo, fields=[SKY, NOTE])
    item = _item(repo)
    between(
        tried(lambda: save_response(repo, item, ItemResponseSave(values={"sky": "rain"}))),
        "FROM project_column",
        lambda: apply_schema(repo, _without_rain(repo)),
    )
    assert get_response(repo, item).values == {}


def test_a_change_that_maps_holds_the_pictures_and_the_videos(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same told on SQLite too, where holding them does nothing."""
    repo = _project(SetupType.VIDEO_DETECTION)
    _change(repo, fields=[SKY])
    held: list[str] = []
    monkeypatch.setattr(
        scope, "lock_selected", lambda _conn, rows: held.append(rows.get_final_froms()[0].name)
    )
    apply_schema(repo, _without_rain(repo))
    assert held == ["image", "video"]


# ------------------------------------------------------------- assistant
def test_a_field_the_assistant_adds_or_deletes_is_told_of_a_change_since_it_read(
    repo: ProjectRepository, assistant: ToolContext
) -> None:
    args = {"project": repo.folder}
    _done, _class = between(
        lambda: _refused(lambda: add_field(assistant, Arguments(args | {"field": NOTE}))),
        "FROM project_column",
        lambda: repo.classes.add(["van"]),
    )
    assert read_schema(repo).fields == []
    assert repo.classes.names() == ["car", "bus", "van"]

    _change(repo, fields=[NOTE])
    between(
        lambda: _refused(lambda: delete_field(assistant, Arguments(args | {"key": "note", "confirm": True}))),
        "FROM project_column",
        lambda: repo.classes.add(["tram"]),
    )
    assert [field.key for field in read_schema(repo).fields] == ["note"]
    assert repo.classes.names() == ["car", "bus", "van", "tram"]


def _refused(write: object) -> None:
    with pytest.raises(PreconditionFailed):
        write()  # type: ignore[operator]


# --------------------------------------------------------------- columns
def test_a_column_is_worked_out_again_when_what_it_counts_is_taken_away(repo: ProjectRepository) -> None:
    """The column itself stays as it was, so nothing else says that its values are old."""
    _change(
        repo,
        columns=[
            {"key": "reds", "name": "Reds", "source": {"type": "field", "field": "sky"}, "format": "text"}
        ],
        fields=[SKY, NOTE],
    )
    item = _item(repo)
    save_response(repo, item, ItemResponseSave(values={"sky": "rain"}))
    [column] = list_columns(repo.project_scope)

    def shown() -> list[str | None]:
        stored = select(column_value.c.text).where(column_value.c.column_id == column.id)
        with connection() as conn:
            return list(conn.execute(stored).scalars())

    assert shown() == ["rain"]
    apply_schema(repo, _without_rain(repo))
    assert shown() in ([], [None])


# -------------------------------------------------------------- versions
def test_the_first_change_keeps_the_schema_of_before_as_version_1(repo: ProjectRepository) -> None:
    before = read_schema(repo)
    stored = select(project_schema).where(project_schema.c.project_id == repo.project_id)
    with connection() as conn:
        for row in conn.execute(stored).mappings():  # those that adding the classes left
            conn.execute(project_schema.delete().where(project_schema.c.id == row["id"]))
        conn.commit()
    _change(repo, fields=[NOTE])
    with connection() as conn:
        rows = conn.execute(stored.order_by(project_schema.c.version)).mappings().all()
    assert [(row["version"], row["note"]) for row in rows] == [
        (before.version, "initial"),
        (before.version + 1, None),
    ]
    assert json.loads(rows[0]["document"])["fields"] == []


# --------------------------------------------------------------- derived
@pytest.mark.parametrize("task", ["nowhere", "box"])
def test_a_count_is_worked_out_of_a_task_of_events_only(repo: ProjectRepository, task: str) -> None:
    count = AttributeDef.model_validate({"key": "n", "type": "count", "derive": {"task": task}})
    with pytest.raises(ValidationFailed, match="event task"):
        _change(repo, fields=[count.model_dump(mode="json")])


# ------------------------------------------------------------------ tags
def test_a_tag_that_a_proxy_made_weak_is_the_same_tag() -> None:
    check_tag('"20"', 'W/"20"', "It changed")
    check_tag('"20"', '"19", W/"20"', "It changed")
    with pytest.raises(PreconditionFailed):
        check_tag('"20"', 'W/"19"', "It changed")
