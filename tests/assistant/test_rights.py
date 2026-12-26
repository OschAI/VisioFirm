"""A tool lets a caller do what the route for the same thing lets them do, and no more."""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator

import httpx
import pytest

from tests.assistant.people import Person, new_project, upload
from tests.assistant.routes_of_tools import CASES, Case
from tests.assistant.stubs import stub_models
from tests.webhooking import Receiver
from visiofirm.agent import tools

# What a refusal for want of rights says; anything else is about what was asked for, not who asks.
RIGHTS = re.compile(
    r"This token (is|lacks)|Your role does not|Only an (owner|install administrator) |Only the template|You can(not| only) |Administrators? |"
    r"(Project|Organisation|Webhook|Upload|Job|Template) not found|Unknown (job|template|upload|tool)|No such (job|upload|template|tool)"
)
ARGUMENTS = {tool.name: tool.properties() for tool in tools.every_tool(None)}


class World:
    """What the calls name, all of it the owner's."""

    def __init__(self, people: dict[str, Person], org: str, receiver: str) -> None:
        self.owner, self.org, self.receiver = people["owner"], org, receiver
        self._numbers = itertools.count()
        self.project = self.new_project(images=1)
        self.other = self.new_project()
        self._kept = {name: self._make(name) for name in ("template", "upload", "hook", "job")}

    def new_project(self, images: int = 0) -> str:
        return new_project(self.owner, self.org, f"Rights{next(self._numbers)}", images=images)

    def _make(self, name: str) -> str:
        number = next(self._numbers)
        if name == "project":
            return self.new_project()
        if name == "upload":
            return upload(self.owner, a_png=b"x")
        if name == "template":
            return self.owner.call("save_template", name=f"Rights {number}", project=self.project)["key"]
        if name == "hook":
            return str(
                self.owner.call("create_webhook", project=self.project, url=self.receiver, confirm=True)["id"]
            )
        if name == "job":
            return self._job()
        return f"New{number}"

    def _job(self) -> str:
        from visiofirm.accounts.user import get_user_by_username
        from visiofirm.core.actor import Actor, acting_as

        jobs = self.owner.client.app.state.jobs
        with acting_as(Actor(user_id=get_user_by_username(self.owner.name).id)):
            return jobs.submit("export", f"rights:{next(self._numbers)}", dict, project=self.project).id

    def named(self, case: Case) -> dict[str, str]:
        wanted = set(re.findall(r"\{(\w+)\}", f"{case.path}{case.arguments}{case.body}"))
        fixed = {"org": self.org, "receiver": self.receiver, "project": self.project, **self._kept}
        spent = wanted & {"new", "project", "template", "upload", "hook"} if case.spends else set()
        return {name: self._make(name) if name in spent else fixed[name] for name in wanted}


def _filled(value: object, named: dict[str, str]) -> object:
    if isinstance(value, dict):
        return {key: _filled(item, named) for key, item in value.items()}
    if isinstance(value, list):
        return [_filled(item, named) for item in value]
    return re.sub(r"\{(\w+)\}", lambda m: named[m[1]], value) if isinstance(value, str) else value


def _refusal_of_tool(person: Person, case: Case, named: dict[str, str]) -> str | None:
    person = person.in_session("rights") if case.tool == "undo_my_session" else person
    confirm = {"confirm": True} if "confirm" in ARGUMENTS[case.tool] else {}
    out = person.answer(case.tool, **_filled(case.arguments, named), **confirm)
    if "isError" not in out:
        return out["detail"]
    said = out["content"][0]["text"] if out["isError"] else ""
    return said if RIGHTS.match(said) else None


def _refusal_of_route(person: Person, case: Case, named: dict[str, str]) -> str | None:
    body = {} if case.body is None else {"json": _filled(case.body, named)}
    answer: httpx.Response = person.client.request(case.method, _filled(case.path, named), **body)
    assert answer.status_code != 405, case
    said = "" if answer.is_success else str(answer.json()["detail"])
    return said if answer.status_code == 403 or RIGHTS.match(said) else None


@pytest.fixture(scope="module")
def world(people: dict[str, Person], org: str) -> Iterator[World]:
    receiver = Receiver()
    with pytest.MonkeyPatch.context() as patch:
        stub_models(patch)
        yield World(people, org, receiver.url)
    receiver.close()
    for person in people.values():  # other modules record what is listed
        for template in person.client.get("/templates").json():
            person.client.delete(f"/templates/{template['key']}")


@pytest.fixture(scope="module")
def callers(people: dict[str, Person], world: World) -> dict[str, Person]:
    owner = people["owner"]
    return {
        "stranger": people["outsider"],
        "viewer": people["viewer"],
        "member": people["editor"],
        "a token of another project": owner.with_token(projects=[world.other]),
        "a token of this project": owner.with_token(projects=[world.project]),
        "a token that reads": owner.with_token(scopes=("read",)),
        "a token that writes": owner.with_token(scopes=("read", "write")),
        "administrator": people["admin"],
        "owner": owner,
    }


def test_every_tool_has_its_route_in_the_table() -> None:
    assert {case.tool for case in CASES} == {tool.name for tool in tools.every_tool(None)}


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"{case.tool}-{case.method}")
def test_a_tool_refuses_whom_its_route_refuses(callers: dict[str, Person], world: World, case: Case) -> None:
    found = {}
    if case.stricter:
        assert _refusal_of_tool(callers["owner"], case, world.named(case)) is None
    for who, person in callers.items():
        by_tool = _refusal_of_tool(person, case, world.named(case))
        by_route = _refusal_of_route(person, case, world.named(case))
        if (by_tool is None) != (by_route is None) and not (case.stricter and by_tool):
            found[who] = {"tool": by_tool, "route": by_route}
    assert not found
