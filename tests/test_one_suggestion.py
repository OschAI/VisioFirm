"""One suggestion of a model, accepted or rejected by its id: over the API, with both clients, by the assistant's tools."""

from __future__ import annotations

import asyncio
import io

import httpx
import pytest
from PIL import Image

from tests.live_server import serving


@pytest.fixture(scope="module")
def server():
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("One", "Suggestion", "onebyone", "one@one.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username("onebyone").id)
    with serving(visiofirm.create_app()) as url:
        yield {"url": url, "key": key}


@pytest.fixture
def project(server, tmp_path, request):
    """A project with three unsure suggestions on its image, and their ids."""
    from visiofirm import Box, Client

    picture = io.BytesIO()
    Image.new("RGB", (60, 60)).save(picture, "PNG")
    (tmp_path / "p.png").write_bytes(picture.getvalue())
    made = Client(server["url"], api_key=server["key"]).create_project(
        request.node.name.title().replace("_", "")[:30],
        setup_type="Bounding Box",
        classes=["car"],
        files=[tmp_path],
    )
    made.save_predictions("p.png", [Box("car", x, 3, 6, 6, confidence=0.2) for x in (2, 12, 22)])
    return made


def ids(project) -> tuple[list[int], int]:
    """The suggestions left, and how many annotations there are."""
    page = project.annotations("p.png")
    return [found.id for found in page.predictions], len(page.annotations)


def test_over_the_api(server, project):
    (first, second, third), _ = ids(project)
    with httpx.Client(
        base_url=f"{server['url']}/api/v1/projects/{project.name}",
        headers={"Authorization": f"Bearer {server['key']}"},
    ) as api:
        accept = lambda **body: api.post("/predictions/accept", json=body).json()  # noqa: E731
        # A confidence asked for still counts, and is 0.5 where no suggestion is named.
        assert accept(annotation_ids=[first], min_confidence=0.5)["accepted"] == 0
        assert accept(images=["p.png"])["accepted"] == 0
        assert accept(annotation_ids=[first], dry_run=True)["would_accept"] == 1
        assert accept(annotation_ids=[first])["accepted"] == 1
        assert api.delete("/predictions", params={"annotation_id": second}).json()["deleted"] == 1
    assert ids(project) == ([third], 1)


def test_with_the_client(project):
    (first, second, third), _ = ids(project)
    assert project.accept_predictions(annotation_ids=[first]).accepted == 1
    assert project.discard_predictions(annotation_ids=[second]).deleted == 1
    assert ids(project) == ([third], 1)


def test_with_the_async_client(server, project):
    from visiofirm import AsyncClient

    (first, second, third), _ = ids(project)

    async def decide() -> tuple[int, int | None]:
        async with AsyncClient(server["url"], api_key=server["key"]) as vf:
            same = await vf.project(project.name)
            kept = await same.accept_predictions(annotation_ids=[first])
            gone = await same.discard_predictions(annotation_ids=[second])
            return kept.accepted, gone.deleted

    assert asyncio.run(decide()) == (1, 1)
    assert ids(project) == ([third], 1)


def test_by_the_assistants_tools(server, project):
    (first, second, third), _ = ids(project)
    for tool, chosen in (("accept_predictions", first), ("discard_predictions", second)):
        arguments = {"project": project.name, "annotation_ids": [chosen], "confirm": True}
        answer = httpx.post(
            f"{server['url']}/api/v1/agent/tools/{tool}",
            json={"arguments": arguments},
            headers={"Authorization": f"Bearer {server['key']}"},
        ).json()
        assert not answer["isError"], answer
    assert ids(project) == ([third], 1)


def test_the_tool_takes_the_sure_ones_as_the_api_does(server, project):
    """The preview says from which confidence on, so that nobody confirms more than they think."""

    def tool(**chosen) -> dict:
        answer = httpx.post(
            f"{server['url']}/api/v1/agent/tools/accept_predictions",
            json={"arguments": {"project": project.name, **chosen}},
            headers={"Authorization": f"Bearer {server['key']}"},
        ).json()
        assert not answer["isError"], answer
        return answer["structuredContent"]

    (first, *_), _ = ids(project)
    asked = tool()
    assert (asked["would_accept"], asked["min_confidence"]) == (
        project.accept_predictions(dry_run=True).would_accept,
        0.5,
    )
    assert tool(annotation_ids=[first])["would_accept"] == 1
    assert tool(min_confidence=0)["would_accept"] == 3


def test_a_save_made_before_a_colleague_accepted_is_refused(server, project):
    """An old copy still has it as a suggestion, or not at all: neither goes over what was accepted since."""
    (first, *_), _ = ids(project)
    with httpx.Client(
        base_url=f"{server['url']}/api/v1/projects/{project.name}",
        headers={"Authorization": f"Bearer {server['key']}"},
    ) as api:
        read = api.get("/images/p.png/annotations").json()
        assert api.post("/predictions/accept", json={"annotation_ids": [first]}).json()["accepted"] == 1
        for old in (read["predictions"], []):
            late = api.put(
                "/images/p.png/annotations",
                json={"annotations": old, "draft": True},
                headers={"If-Match": read["etag"]},
            )
            assert late.status_code == 412, late.text
    assert ids(project)[1] == 1
