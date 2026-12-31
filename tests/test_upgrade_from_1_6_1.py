"""A real 1.6.1 install, upgraded: the same questions get the same answers.

``tests/v161/install.zip`` was made by running 1.6.1 (see
``tests/v161/generate.py``): a project of every preset with annotations,
predictions, drafts, flags, video frames, commits and tags, plus people, a
workspace, a token, preferences, a merge request and an agent's chat.
Its ``expected.json`` is what 1.6.1 answered about it over REST, exports included.
"""

from __future__ import annotations

import json
import re
import zipfile
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
import yaml
from alembic import command
from alembic.script import ScriptDirectory
from v161.observe import JSON, _digest
from v161.unpacked import HERE, ask, database_of, unpack

from visiofirm.db.engine import create
from visiofirm.db.project_schema import build_document
from visiofirm.db.schema import _config
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import project, project_schema
from visiofirm.domain import SetupType
from visiofirm.services.scenes import support

with zipfile.ZipFile(HERE / "install.zip") as _install:
    EXPECTED: dict[str, JSON] = json.loads(_install.read("expected.json"))


@pytest.fixture(scope="module")
def cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return unpack("install.zip", tmp_path_factory.mktemp("v161"))


@pytest.fixture(scope="module")
def database_url(cache: Path) -> Iterator[str]:
    with database_of(cache) as url:
        yield url


@pytest.fixture(scope="module")
def answers(cache: Path, database_url: str) -> dict[str, JSON]:
    key = EXPECTED["generated"]["keys"]["ada"]  # type: ignore[index,call-overload]
    return ask("ask_again.py", cache, database_url, str(key))  # type: ignore[return-value]


def _differences(old: JSON, new: JSON, at: str = "") -> Iterator[str]:
    """Where ``new`` no longer says what ``old`` did. Keys and flags added since are no difference."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key, value in old.items():
            here = f"{at}/{key}"
            if key not in new:
                yield f"{here}: gone, was {value!r}"
            else:
                yield from _differences(value, new[key], here)
    elif isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            yield f"{at}: {len(old)} items, now {len(new)}"
        for index, (before, after) in enumerate(zip(old, new, strict=False)):
            yield from _differences(before, after, f"{at}/{index}")
    elif isinstance(old, str) and isinstance(new, str) and TIME.fullmatch(old) and TIME.fullmatch(new):
        if _moment(old) != _moment(new):
            yield f"{at}: {old}, now {new}"
    elif old != new:
        yield f"{at}: {old!r}, now {new!r}"


TIME = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)?")


def _moment(text: str) -> datetime:
    found = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return found if found.tzinfo else found.replace(tzinfo=UTC)


# What this version answers differently on purpose, and why.
INTENDED = {
    # Objects of a video carry their track's number in exports; 1.6.1 wrote none, or -1.
    r"/projects/Vide\w+/exports/\w+@main/annotations/(coco_video\.json|clip\.mp4\.txt)": 4,
    # 1.6.1 said the project had no annotated videos, which was not the reason.
    r"/projects/Vide\w+/exports/\w+@v1/refused": 6,
    # ... nor why it could not export a version of label maps, whose pixels its commits left out.
    r"/projects/SemaSegm/exports/\w+@v1/refused": 2,
    # Versions keep label maps' pixels and videos' tracks now, so those commits differ from the
    # project: UNCOMMITTED says by how much.
    r"/projects/SemaSegm/uncommitted/.*": 9,
    r"/projects/Vide\w+/uncommitted/.*": 12,
    r"/projects/(SemaSegm|Vide\w+)/versions/uncommitted_images": 3,
    # The install's token was made just before the project it names. One older than its project may
    # have been for a deleted one of that name, so the upgrade takes the project off it.
    r"/tokens/0/projects": 1,
    # What a model proposes is a suggestion everywhere, and one image is not "1 images": the same advice, in those words.
    r"/projects/\w+/balance/suggestions/\d+": 10,
    # COCO's area is what a polygon encloses; 1.6.1 wrote that of the rectangle around it.
    r"/projects/Segm/exports/COCO@\w+/annotations/instances_train\.json": 2,
    # Each COCO file named a licence, CC BY 4.0, that nobody had chosen.
    r"/projects/(BounBox|SemaSegm)/exports/COCO@\w+/annotations/instances_train\.json": 3,
    # Every object of a video has a number of its own in its masks; 1.6.1 counted class by class.
    r"/projects/VideSegm/exports/MASK_SEQUENCE@main/masks/.*\.png": 3,
    # The masks of a project of boxes are its boxes, filled; 1.6.1 left them black.
    r"/projects/BounBox/exports/MASK@\w+/\w+/labels/.*\.png": 5,
    # Without images to validate on, `val` was empty and Ultralytics did not start; it names those of `train`.
    r"/projects/(BounBox|OrieBounBox|Segm)/exports/YOLO@\w+/data\.yaml": 6,
    # KITTI counts a box's angle from +x; 1.6.1 wrote the one from +z.
    r"/projects/3DBounBox/exports/KITTI_3D@\w+/(README|train/label_2/\w+)\.txt": 7,
    r"/projects/3DScen/exports/KITTI_3D@\w+/(README|train/label_2/\w+)\.txt": 0
    if support.missing_modules()
    else 5,
    # Edits save themselves for whoever has not turned that off since; only what differs from the default is stored.
    r"/preferences/autosave": 1,
}
# Images that differ from the last version, after 1.6.1's own count of them: every annotated one,
# as 1.6.1 committed none of its pixels or tracks.
UNCOMMITTED = {"SemaSegm": (2, 4), "VideDete": (1, 3), "VideSegm": (1, 3)}


def test_every_question_gets_the_answer_1_6_1_gave(answers: dict[str, JSON]) -> None:
    asked = {key: value for key, value in EXPECTED.items() if key != "generated"}
    found = list(_differences(asked, answers))
    if support.missing_modules():
        # Reading a scene takes the scenes extra: without it, each of its exports says so.
        exports = answers["projects"]["3DScen"]["exports"]  # type: ignore[index,call-overload]
        assert all("scenes" in str(export["refused"]) for export in exports.values())
        found = [line for line in found if not line.startswith("/projects/3DScen/exports/")]
    for pattern, count in INTENDED.items():
        matching = [line for line in found if re.fullmatch(pattern, line.split(": ", 1)[0])]
        assert len(matching) == count, (pattern, matching)
        found = [line for line in found if line not in matching]
    assert found == []


def test_the_images_a_1_6_1_version_could_not_hold_are_uncommitted(answers: dict[str, JSON]) -> None:
    before, now = EXPECTED["projects"], answers["projects"]
    for name, counts in UNCOMMITTED.items():
        for asked, count in zip((before, now), counts, strict=True):
            project = asked[name]  # type: ignore[index,call-overload]
            assert project["versions"]["uncommitted_images"] == count
            assert project["uncommitted"]["summary"]["images_changed"] == count
            assert len(project["uncommitted"]["images"]) == count


TASKS = {
    SetupType.BOUNDING_BOX: "box",
    SetupType.ORIENTED_BOUNDING_BOX: "obb",
    SetupType.SEGMENTATION: "polygon",
    SetupType.CLASSIFICATION: "classification",
    SetupType.BOUNDING_BOX_3D: "box3d",
    SetupType.SCENE_3D: "box3d",
    SetupType.SEMANTIC_SEGMENTATION: "mask",
    SetupType.VIDEO_DETECTION: "box",
    SetupType.VIDEO_SEGMENTATION: "polygon",
}


def test_an_upgraded_project_has_one_version_of_its_schema(
    answers: dict[str, JSON], database_url: str
) -> None:
    """Its preset's one task with the classes 1.6.1 listed, in their order, and nothing 1.6.1 did not have."""
    upgraded = create(database_url)
    with upgraded.connect() as conn:
        ids = {row.name: row.id for row in conn.execute(sa.select(project))}
        documents = {name: build_document(conn, ProjectScope(id_, HERE)) for name, id_ in ids.items()}
        assert conn.execute(sa.select(project_schema)).all() == []
    upgraded.dispose()
    assert documents.keys() == EXPECTED["projects"].keys()
    for name, document in documents.items():
        before = EXPECTED["projects"][name]["detail"]  # type: ignore[index,call-overload]
        preset = SetupType(before["setup_type"])
        [task] = document.tasks
        assert (document.version, document.setup_type, document.media) == (1, preset, preset.media)
        assert [cls.name for cls in task.classes] == before["classes"]
        assert not any(cls.attributes or cls.skeleton or cls.hotkey for cls in task.classes)
        assert task.key == task.type == TASKS[preset]
        assert not (document.fields or document.columns or document.field_weights)


def test_the_upgraded_database_is_whole(answers: dict[str, JSON], database_url: str) -> None:
    """At this version's head, with no row pointing at nothing."""
    upgraded = create(database_url)
    with upgraded.connect() as conn:
        revision = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
        assert revision == ScriptDirectory.from_config(_config()).get_current_head()
        if upgraded.dialect.name == "sqlite":
            assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
            assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
    upgraded.dispose()


def test_the_upgraded_database_goes_back_to_what_a_beta_reads_and_up_again(
    answers: dict[str, JSON], database_url: str
) -> None:
    upgraded = create(database_url)
    config = _config()
    config.attributes["connection"] = upgraded

    def held() -> dict[str, list[object]]:
        tables = sa.MetaData()
        tables.reflect(upgraded)
        with upgraded.begin() as conn:  # measured by the export or the page, and again by the next one
            conn.execute(sa.update(tables.tables["video"]).values(picture_times=None, begins_at=None))
            return {t.name: sorted(map(repr, conn.execute(sa.select(t)).all())) for t in tables.sorted_tables}

    before = held()
    assert before["dataset_commit"]
    command.downgrade(config, "0025_readable_json")
    commit = sa.table("dataset_commit", sa.column("manifest", sa.LargeBinary))
    with upgraded.connect() as conn:
        for packed in conn.execute(sa.select(commit.c.manifest)).scalars():
            assert all(isinstance(digest, str) for digest in json.loads(zlib.decompress(packed)).values())
    command.upgrade(config, "head")
    command.check(config)
    assert held() == before
    upgraded.dispose()


def test_the_day_an_export_was_made_is_no_difference() -> None:
    def digest(label: str, year: int, day: str) -> str:
        manifest = {"names": [label], "VisioFirm": {"year": year, "date_created": day}}
        return _digest("data.yaml", yaml.dump(manifest, default_flow_style=False).encode())

    recorded = digest("cat", 2026, "2026-12-17")
    assert digest("cat", 2027, "2027-03-01") == recorded
    assert digest("dog", 2026, "2026-12-17") != recorded
