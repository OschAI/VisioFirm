"""A setting left out of a change stays as it is, over REST, both SDK clients, the CLI and the agent tools."""

from __future__ import annotations

import httpx
import pyotp
import pytest
import test_sdk_reach
from test_sdk_reach import account, both, close, got, photos

from visiofirm.accounts import twofactor
from visiofirm.accounts.administrators import admins, set_admins, signup_policy
from visiofirm.accounts.user import User, get_user_by_username
from visiofirm.agent import tools
from visiofirm.cli import main
from visiofirm.errors import VisioFirmError

pytestmark = pytest.mark.slow

url = test_sdk_reach.url


@pytest.fixture
def boss(url):
    """An administrator with two-step sign-in, whose key therefore works while the install requires it."""
    name = "keeper"
    user = get_user_by_username(name)
    if user is None:
        from visiofirm.accounts.user import create_user

        create_user("Set", "Tings", name, f"{name}@sdk.test", "pw-long-enough", "acme")
        user = get_user_by_username(name)
    from visiofirm.accounts.user import generate_api_key

    before = admins()
    set_admins([*before, user.id])
    twofactor.confirm(user.id, pyotp.TOTP(twofactor.begin(user.id, f"{name}@sdk.test").secret).now())
    key = generate_api_key(user.id)
    rest = httpx.Client(base_url=f"{url}/api/v1", headers={"Authorization": f"Bearer {key}"})
    yield rest, key, User.of(user)
    assert rest.put("/admin/signup", json={"mode": "open", "require_two_factor": False}).status_code == 200
    rest.put("/admin/incidents/settings", json={"retention_days": 90, "max_events": 50})
    twofactor.disable(user.id)
    set_admins(before)


def _rule() -> tuple[str, bool]:
    policy = signup_policy()
    return policy.mode, policy.require_two_factor


def test_the_two_step_rule_survives_a_change_of_mode_over_rest(boss):
    rest, _, _ = boss
    assert rest.put("/admin/signup", json={"mode": "open", "require_two_factor": True}).status_code == 200
    for mode in ("invite", "closed"):
        changed = rest.put("/admin/signup", json={"mode": mode})
        assert changed.json()["signup"] == {"mode": mode, "require_two_factor": True}
        assert _rule() == (mode, True)
    assert rest.put("/admin/signup", json={"mode": "open", "require_two_factor": False}).status_code == 200
    assert _rule() == ("open", False)


@both
async def test_the_two_step_rule_survives_a_change_of_mode_in_the_sdk(kind, url, boss):
    vf = kind(url, api_key=boss[1])
    await got(vf.admin.set_signup("open", require_two_factor=True))
    assert (await got(vf.admin.set_signup("invite"))).signup.require_two_factor
    assert _rule() == ("invite", True)
    assert not (await got(vf.admin.set_signup("open", require_two_factor=False))).signup.require_two_factor
    await close(vf)


def test_the_two_step_rule_survives_a_change_of_mode_in_the_cli(url, boss, monkeypatch, capsys):
    monkeypatch.setenv("VISIOFIRM_TOKEN", boss[1])

    def signup(*args: str) -> tuple[str, bool]:
        assert main(["admin", "signup", *args, "--server", url]) == 0, capsys.readouterr().err
        return _rule()

    assert signup("open", "--require-two-factor") == ("open", True)
    assert signup("invite") == ("invite", True)
    assert signup("open", "--no-require-two-factor") == ("open", False)


def test_the_two_step_rule_survives_a_change_of_mode_by_an_agent(boss):
    ctx = tools.ToolContext(user=boss[2])
    for args, expected in (
        ({"mode": "open", "require_two_factor": True}, ("open", True)),
        ({"mode": "invite"}, ("invite", True)),
        ({"mode": "open", "require_two_factor": False}, ("open", False)),
    ):
        done = tools.call(ctx, "admin_set_signup", args)
        assert (done.data["mode"], done.data["require_two_factor"]) == expected == _rule()


def test_incident_retention_changes_one_setting_at_a_time_over_rest(boss):
    rest, _, _ = boss
    kept = {"retention_days": 365, "max_events": 500}
    rest.put("/admin/incidents/settings", json=kept)
    for change in ({"max_events": 400}, {"retention_days": 300}, {}):
        kept |= change
        assert rest.put("/admin/incidents/settings", json=change).json() == kept
        assert rest.get("/admin/incidents/settings").json() == kept


@both
async def test_incident_retention_changes_one_setting_at_a_time_in_the_sdk(kind, url, boss):
    vf = kind(url, api_key=boss[1])
    await got(vf.admin.set_incident_settings(retention_days=365, max_events=500))
    changed = await got(vf.admin.set_incident_settings(max_events=400))
    assert (changed.retention_days, changed.max_events) == (365, 400)
    assert (await got(vf.admin.set_incident_settings())) == changed
    await close(vf)


@both
async def test_a_member_keeps_their_role_when_none_is_given(kind, url):
    _, key, _ = account("orgs", kind)
    vf = kind(url, api_key=key)
    rest = httpx.Client(base_url=f"{url}/api/v1", headers={"Authorization": f"Bearer {key}"})
    org = (await got(vf.create_org(f"Roles {kind.__name__}"))).slug
    people = {role: account(role, kind)[0] for role in ("viewer", "owner", "new")}
    for role in ("viewer", "owner"):
        await got(vf.set_member(org, people[role], role))
    for role in ("viewer", "owner"):
        assert (await got(vf.set_member(org, people[role]))).role == role
        assert rest.put(f"/orgs/{org}/members", json={"username": people[role]}).json()["role"] == role
    # Someone new still joins as an editor.
    assert (await got(vf.set_member(org, people["new"]))).role == "editor"
    roles = {member.username: member.role for member in await got(vf.members(org))}
    assert [roles[people[role]] for role in ("viewer", "owner", "new")] == ["viewer", "owner", "editor"]
    await close(vf)


@both
async def test_project_settings_keep_what_a_change_leaves_out(kind, url, tmp_path):
    name, key, _ = account("rules", kind)
    vf = kind(url, api_key=key)
    rest = httpx.Client(base_url=f"{url}/api/v1", headers={"Authorization": f"Bearer {key}"})
    org = (await got(vf.create_org(f"Rules {kind.__name__}"))).slug
    folder = photos(tmp_path / "in", 1)
    project = await got(
        vf.create_project(None, setup_type="Bounding Box", classes=["car"], files=[folder], org=org)
    )
    style = {"defaults": {"stroke_width": 5}, "classes": {"car": {"stroke_color": "#112233"}}}
    await got(
        project.update_settings(
            workflow={"review": "all", "skip_comment": True, "task_limit": 9, "self_review": False},
            annotators={"blind": False},
            annotation_style=style,
        )
    )

    async def check(**changed):
        settings = await got(project.settings())
        rules = settings.workflow
        assert (rules.review, rules.skip_comment, rules.task_limit) == ("all", True, changed["task_limit"])
        assert rules.overlap == changed["overlap"] and settings.annotators.blind is False
        assert settings.annotation_style.classes["car"].stroke_color == "#112233"
        assert settings.annotation_style.defaults.stroke_width == changed["stroke_width"]

    await got(project.update_settings(workflow={"overlap": 2}, annotators={}))
    await check(overlap=2, task_limit=9, stroke_width=5)
    changed = rest.patch(
        f"/projects/{project.name}/settings",
        json={"workflow": {"overlap": 3}, "annotation_style": {"defaults": {"stroke_width": 6}}},
    )
    assert changed.status_code == 200, changed.text
    await check(overlap=3, task_limit=9, stroke_width=6)
    ctx = tools.ToolContext(user=User.of(get_user_by_username(name)))
    tools.call(ctx, "update_project_settings", {"project": project.name, "workflow": {"task_limit": None}})
    await check(overlap=3, task_limit=None, stroke_width=6)
    await got(project.set_annotation_style({"defaults": {"stroke_width": 7}}))
    await check(overlap=3, task_limit=None, stroke_width=7)

    # A guide is one text: a request that does not carry it is a mistake, not an empty guide.
    await got(project.set_guide("Vans are cars."))
    assert rest.put(f"/projects/{project.name}/guide", json={}).status_code == 422
    assert await got(project.guide()) == "Vans are cars."
    await close(vf)


@both
async def test_the_grid_layout_keeps_what_a_change_leaves_out(kind, url, tmp_path):
    _, key, _ = account("grid", kind)
    vf = kind(url, api_key=key)
    rest = httpx.Client(base_url=f"{url}/api/v1", headers={"Authorization": f"Bearer {key}"})
    folder = photos(tmp_path / "in", 1)
    project = await got(vf.create_project(None, setup_type="Bounding Box", classes=["car"], files=[folder]))
    await got(project.set_grid_view(columns=["filename", "objects"], per_row=4, sort="-updated"))
    changed = await got(project.set_grid_view(per_row=6))
    assert (changed.columns, changed.per_row, changed.sort) == (["filename", "objects"], 6, "-updated")
    changed = rest.put(f"/projects/{project.name}/grid-view", json={"sort": None})
    assert changed.json() == {"columns": ["filename", "objects"], "per_row": 6, "filter": None, "sort": None}
    cleared = await got(project.set_grid_view(columns=[], per_row=None))
    assert (cleared.columns, cleared.per_row) == ([], None)
    with pytest.raises(VisioFirmError):
        await got(project.set_grid_view(per_row=13))
    await close(vf)
