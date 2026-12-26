"""The tools a model or an MCP client is offered, and what they answer, are those on record.

An agent's instructions name these tools and read these answers, so a change here breaks agents that work
today. After one that is meant: ``VF_UPDATE_GOLDEN=1 pytest tests/assistant``, read the diff, and name it in
the changelog.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.assistant import walk_images, walk_media, walk_projects
from tests.assistant.people import Person
from tests.assistant.shapes import Recorder, answer_shape
from tests.assistant.stubs import stub_models
from tests.assistant.test_undo_or_ask import ADDS
from tests.assistant.writes import lost, noted
from tests.webhooking import Receiver
from visiofirm.accounts.user import User
from visiofirm.agent import tools
from visiofirm.services.scenes import support

# What a booking rewrites: whose turn an image is, and until when.
BOOKED = {"claim_image": {"image", "image_claim"}, "skip_image": {"review_assignment", "image_claim"}}
GOLDEN = Path(__file__).with_name("golden")


@pytest.fixture(scope="module")
def prefix() -> str:
    return "told"


def _is_on_record(name: str, found: object) -> None:
    path = GOLDEN / f"{name}.json"
    text = json.dumps(found, indent=1, ensure_ascii=False) + "\n"
    if os.environ.get("VF_UPDATE_GOLDEN"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert json.loads(text) == json.loads(path.read_text(encoding="utf-8"))


def test_every_tool_is_offered_as_before() -> None:
    ctx = tools.ToolContext(user=User(0, "nobody", "", "", "", ""))
    offered = {
        tool.name: tool.describe() | {"aliases": list(tool.aliases), "policy": tools.policy_for(ctx, tool)}
        for tool in tools.every_tool(None)
    }
    assert len(offered) == len(tools.every_tool(None))
    _is_on_record("tools", dict(sorted(offered.items())))


@pytest.mark.slow
def test_every_tool_answers_as_before(people: dict[str, Person], org: str, tmp_path: Path) -> None:
    if support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    every = tools.every_tool(None)
    do = Recorder({tool.name for tool in every if tool.destructive})
    receiver = Receiver()
    with pytest.MonkeyPatch.context() as patch:
        stub_models(patch)
        try:
            with noted(patch) as written, lost(patch, ADDS) as taken:
                walk_images.images(do, people, org)
                walk_images.people_at_work(do, people, org)
                walk_images.models(do, people, org)
                walk_projects.projects(do, people, org)
                walk_projects.classes(do, people, org)
                walk_projects.schemas(do, people, org)
                walk_projects.organisations(do, people, receiver.url)
                walk_projects.own_things(do, people)
                walk_projects.administration(do, people, org)
                walk_media.videos(do, people, org, tmp_path)
                walk_media.three_d(do, people, org)
                walk_media.text_and_labels(do, people, org)
        finally:
            receiver.close()
    called = {name.partition(":")[0].removesuffix(" (dry run)") for name in do.shapes}
    assert called == {tool.name for tool in every}
    # One that stores something says so: by its scope or its mark, else by what an undo does with it.
    silent = {t.name for t in every if t.scope == "read" and not t.destructive and t.unasked is None}
    assert {name: where for name, where in written.items() if name in silent} == {}
    # One that runs unasked as it only adds leaves what was there; a booking is noted in its own row.
    assert {name: set(rows) for name, rows in taken.items()} == BOOKED
    do.shapes["(refused)"] = answer_shape(people["owner"].answer("get_project", project="none"))
    _is_on_record("answers", dict(sorted(do.shapes.items())))
