"""Invitations, the sign-up policy, disabled accounts, the admin console's API and every way it refuses."""

from __future__ import annotations

import io
import json

import httpx
import pytest
from live_server import serving
from PIL import Image
from png_headers import claimed_png


@pytest.fixture(scope="module")
def install():
    """An administrator, an organisation owner and a plain member, on a live server.

    A live server rather than a TestClient so the SDK and the CLI are tested
    as they are used: over HTTP.
    """
    import visiofirm
    from visiofirm.accounts.administrators import admins, set_admins
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys, ids = {}, {}
    for name in ("boss", "owner", "member"):
        create_user("Ad", "Min", name, f"{name}@admin.test", "pw-long-enough", "acme")
        ids[name] = get_user_by_username(name).id
        keys[name] = generate_api_key(ids[name])
    before = admins()
    set_admins([ids["boss"]])
    with serving(visiofirm.create_app()) as url:
        yield {"url": url, "keys": keys, "ids": ids}
    set_admins(before)


def _api(install, user: str | None = None, token: str | None = None) -> httpx.Client:
    secret = token or install["keys"][user]
    return httpx.Client(base_url=f"{install['url']}/api/v1", headers={"Authorization": f"Bearer {secret}"})


def _browser(install, username: str, password: str = "pw-long-enough") -> httpx.Client:
    browser = httpx.Client(base_url=install["url"], follow_redirects=False)
    signed_in = browser.post("/auth/login", data={"identifier": username, "password": password})
    assert signed_in.status_code == 303, signed_in.text
    return browser


def _refused(response: httpx.Response, reason: str) -> None:
    assert response.status_code == 403, response.text
    body = response.json()
    assert body["error"] == "admin_required" and body["context"]["reason"] == reason, body


# --------------------------------------------------------------- refusals
def test_a_non_admin_session_and_token_are_refused_with_a_reason(install):
    from visiofirm.accounts import tokens

    _refused(_api(install, "member").get("/admin/overview"), "not_admin")
    member = _browser(install, "member")
    _refused(member.get("/api/v1/admin/users"), "not_admin")
    raw, _ = tokens.create(install["ids"]["member"], "member pat")
    _refused(_api(install, token=raw).get("/admin/audit"), "not_admin")
    # The page answers 403 with words, not a stack trace or JSON.
    page = member.get("/admin")
    assert (
        page.status_code == 403 and "for install administrators" in page.text and "Traceback" not in page.text
    )
    assert member.get("/admin/users").status_code == 403


def test_an_admin_token_without_the_admin_scope_is_refused(install):
    from visiofirm.accounts import tokens

    raw, _ = tokens.create(install["ids"]["boss"], "read only", scopes=["read"])
    response = _api(install, token=raw).get("/admin/overview")
    _refused(response, "token_scope")
    assert response.json()["detail"] == "This token lacks the admin scope"


def test_an_admin_token_stops_working_when_its_owner_stops_being_an_admin(install):
    from visiofirm.accounts import tokens
    from visiofirm.accounts.administrators import set_admins

    raw, _ = tokens.create(install["ids"]["owner"], "owner's admin token")
    set_admins([install["ids"]["boss"], install["ids"]["owner"]])
    assert _api(install, token=raw).get("/admin/users").status_code == 200
    set_admins([install["ids"]["boss"]])
    _refused(_api(install, token=raw).get("/admin/users"), "not_admin")


def test_the_mcp_server_is_an_agent_with_an_administrators_own_key_too(install):
    """Without a session of an agent, `serve --no-session` say, only its name tells."""
    server = _api(install, "boss")
    assert "admin_users" in {t["name"] for t in server.get("/agent/tools").json()}
    server.headers["User-Agent"] = "visiofirm-mcp"
    assert not any(t["admin"] for t in server.get("/agent/tools").json())
    _refused(server.get("/admin/users"), "agents_off")


def test_mcp_agents_get_no_admin_tools_until_the_switch_is_on(install):
    from visiofirm.accounts import tokens
    from visiofirm.agent import mcp_setup

    for name in ("boss", "member"):
        mcp_setup.set_enabled(install["ids"][name], True)

    raw, _ = tokens.create(install["ids"]["boss"], "MCP: Claude Code", client_id="mcp:claude-code")
    agent = _api(install, token=raw)
    names = {t["name"] for t in agent.get("/agent/tools").json()}
    assert "admin_overview" not in names and "list_projects" in names
    called = agent.post("/agent/tools/admin_users", json={"arguments": {}}).json()
    assert called["isError"] and "Agents may not use administrator tools" in called["content"][0]["text"]
    _refused(agent.get("/admin/users"), "agents_off")

    boss = _api(install, "boss")
    assert boss.put("/admin/settings/agents-administer", json={"enabled": True}).json()[
        "agents_may_administer"
    ]
    try:
        names = {t["name"] for t in agent.get("/agent/tools").json()}
        assert {"admin_overview", "admin_users", "admin_audit", "admin_set_signup"} <= names
        users = agent.post(
            "/agent/tools/admin_users", json={"arguments": {"search": "member@admin.test"}}
        ).json()
        assert not users["isError"]
        assert [u["username"] for u in users["structuredContent"]["users"]] == ["member"]
        # A plain member's agent still sees none of them, switch or not.
        member_raw, _ = tokens.create(install["ids"]["member"], "MCP: Codex", client_id="mcp:codex")
        assert not any(t["admin"] for t in _api(install, token=member_raw).get("/agent/tools").json())
    finally:
        boss.put("/admin/settings/agents-administer", json={"enabled": False})
    audit = boss.get("/admin/audit", params={"channel": "mcp"}).json()
    assert any(e["action"] == "admin.token_used" for e in audit)


def test_the_sdk_raises_admin_required_and_the_cli_exits_non_zero(install, capsys, monkeypatch):
    from visiofirm import Client
    from visiofirm.cli import main
    from visiofirm.errors import AdminRequired, AuthorizationFailed

    with pytest.raises(AdminRequired) as refused:
        Client(install["url"], api_key=install["keys"]["member"]).admin.overview()
    assert isinstance(refused.value, AuthorizationFailed)
    assert refused.value.context["reason"] == "not_admin"

    monkeypatch.setenv("VISIOFIRM_TOKEN", install["keys"]["member"])
    assert main(["admin", "users", "--server", install["url"]]) == 1
    assert "Only an install administrator can do this" in capsys.readouterr().err

    monkeypatch.setenv("VISIOFIRM_TOKEN", install["keys"]["boss"])
    assert main(["admin", "users", "--server", install["url"]]) == 0
    assert "member@admin.test" in capsys.readouterr().out
    assert main(["admin", "overview", "--server", install["url"], "--days", "7"]) == 0
    assert json.loads(capsys.readouterr().out)["usage"]["days"] == 7


# ---------------------------------------------------------------- the console
def test_the_console_reads_real_numbers(install):
    from visiofirm import Client

    owner = _api(install, "owner")
    org = owner.post("/orgs", json={"name": "Counting Lab"}).json()["slug"]
    made = owner.post(
        "/projects", json={"name": "Counted", "setup_type": "Bounding Box", "classes": ["car"], "org": org}
    )
    assert made.status_code == 201, made.text
    png = io.BytesIO()
    Image.new("RGB", (32, 24), "white").save(png, format="PNG")
    uploaded = owner.post(
        "/projects/Counted/images", files=[("files", ("one.png", png.getvalue(), "image/png"))]
    )
    assert uploaded.status_code in (200, 201), uploaded.text
    saved = owner.put(
        "/projects/Counted/images/one.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [1, 1, 10, 10]}]},
    )
    assert saved.status_code == 200, saved.text

    admin = Client(install["url"], api_key=install["keys"]["boss"]).admin
    overview = admin.overview(days=7)
    assert overview.kpis.users >= 3 and overview.kpis.projects >= 1
    assert overview.usage.series[-1].people >= 1
    assert any(item.org == org and item.bytes > 0 for item in overview.storage_by_org)
    usage = admin.usage(days=7, org=org)
    assert [row.model_dump() for row in usage.by_org] == [
        {
            "org": org,
            "name": "Counting Lab",
            "people": 1,
            "accepted": 0,
            "rejected": 0,
            "seconds": 0.0,
            "accuracy": None,
        }
    ]
    project = next(p for p in admin.projects() if p.name == "Counted")
    assert project.images == 1 and project.org == org and project.bytes > 0
    assert next(o for o in admin.orgs() if o.slug == org).owners == ["owner"]
    assert admin.storage().projects_bytes >= project.bytes
    # Sizes and names, not data: the administrator is not a member, so the project stays a 404.
    assert _api(install, "boss").get("/projects/Counted").status_code == 404
    assert any(e.action == "org.created" and e.target == org for e in admin.audit(search="Counting"))


def test_user_actions_disable_sign_out_and_keep_an_administrator(install):
    from visiofirm import Client
    from visiofirm.errors import AuthenticationFailed, Conflict

    admin = Client(install["url"], api_key=install["keys"]["boss"]).admin
    member = next(u for u in admin.users(search="member") if u.username == "member")
    browser = _browser(install, "member")
    assert browser.get("/api/v1/me").status_code == 200

    assert admin.act(member.id, "disable").disabled is True
    assert browser.get("/api/v1/me").status_code == 401
    assert _api(install, "member").get("/me").status_code == 401
    refused = httpx.post(
        f"{install['url']}/auth/login", data={"identifier": "member", "password": "pw-long-enough"}
    )
    assert "disabled" in refused.headers["location"]
    with pytest.raises(AuthenticationFailed):
        Client(install["url"], api_key=install["keys"]["member"]).me()
    # A plugin's authenticator is held to the same rule.
    from visiofirm.accounts.user import User, get_user_by_username
    from visiofirm.core.actor import Actor
    from visiofirm.plugins import registry

    def plugin(token: str, request: object) -> tuple[User, Actor] | None:
        if token != "plugin-token":
            return None
        user = User.of(get_user_by_username("member"))
        return user, Actor(user_id=user.id, kind="human", ip=None, channel="api")

    registry.authenticators.append(plugin)
    try:
        assert _api(install, token="plugin-token").get("/me").status_code == 401
        assert admin.act(member.id, "enable").disabled is False
        assert _api(install, token="plugin-token").get("/me").status_code == 200
    finally:
        registry.authenticators.remove(plugin)
    assert _api(install, "member").get("/me").status_code == 200

    me = next(u for u in admin.users() if u.username == "boss")
    with pytest.raises(Conflict):
        admin.act(me.id, "remove_admin")
    with pytest.raises(Conflict):
        admin.act(me.id, "disable")
    actions = [e.action for e in admin.audit(search="member")]
    assert "user.disable" in actions and "user.enable" in actions


# ----------------------------------------------------------------- invitations
def test_an_invite_link_signs_a_new_person_up_into_the_organisation(install):
    from visiofirm import Client

    owner = Client(install["url"], api_key=install["keys"]["owner"])
    org = owner.request("POST", "/orgs", json={"name": "Invite Lab"})["slug"]
    made = owner.invite(org, role="viewer", expires_in_days=1)
    link = made.link
    assert made.member is None and "/auth/invite/" in link
    assert [i.id for i in owner.invitations(org)] == [made.invitation.id]

    visitor = httpx.Client(base_url=install["url"], follow_redirects=False)
    landing = visitor.get(link)
    assert landing.status_code == 303 and landing.headers["location"].startswith("/auth/register?invite=")
    token = landing.headers["location"].split("invite=")[1]
    form = visitor.get(landing.headers["location"])
    assert "Join Invite Lab" in form.text and "viewer" in form.text
    signed_up = visitor.post(
        "/auth/register",
        data={
            "first_name": "New",
            "last_name": "Comer",
            "username": "newcomer",
            "email": "new@admin.test",
            "password": "pw-long-enough",
            "invite": token,
        },
    )
    assert signed_up.status_code == 303 and "Invite%20Lab" in signed_up.headers["location"]
    member = next(m for m in owner.request("GET", f"/orgs/{org}/members") if m["username"] == "newcomer")
    assert member["role"] == "viewer"

    # A link stays usable for the next person until an owner cancels it.
    owner.cancel_invitation(org, made.invitation.id)
    assert owner.invitations(org) == []
    assert "no%20longer%20valid" in visitor.get(link).headers["location"]

    boss = Client(install["url"], api_key=install["keys"]["boss"]).admin
    actions = {e.action for e in boss.audit(search="newcomer")}
    assert {"user.signed_up", "invitation.accepted"} <= actions


def test_an_emailed_invitation_is_for_that_address_and_existing_accounts_join_at_once(install):
    from visiofirm import Client

    owner = Client(install["url"], api_key=install["keys"]["owner"])
    org = owner.request("POST", "/orgs", json={"name": "Mail Lab"})["slug"]
    joined = owner.invite(org, email="member@admin.test")
    assert joined.member.username == "member" and joined.link is None

    made = owner.invite(org, email="Someone@Elsewhere.test", role="editor")
    token = made.link.split("/auth/invite/")[1]
    visitor = httpx.Client(base_url=install["url"], follow_redirects=False)
    wrong = visitor.post(
        "/auth/register",
        data={
            "first_name": "X",
            "last_name": "Y",
            "username": "wrongperson",
            "email": "other@elsewhere.test",
            "password": "pw-long-enough",
            "invite": token,
        },
    )
    assert "another+email" in wrong.headers["location"] or "another%20email" in wrong.headers["location"]
    # A signed-in account with that address is asked first: opening the link
    # (which another site can make a browser do) joins nobody.
    from visiofirm.accounts.user import create_user

    create_user("Some", "One", "someone", "someone@elsewhere.test", "pw-long-enough")
    someone = _browser(install, "someone")
    asked = someone.get(f"/auth/invite/{token}")
    assert asked.status_code == 200 and "Mail Lab" in asked.text and "editor" in asked.text
    assert "owner" in asked.text and f'action="{install["url"]}/auth/invite/{token}"' in asked.text
    assert all(m["username"] != "someone" for m in owner.request("GET", f"/orgs/{org}/members"))
    accepted = someone.post(f"/auth/invite/{token}")
    assert accepted.status_code == 303 and f"workspace={org}" in accepted.headers["location"]
    assert any(
        m["username"] == "someone" and m["role"] == "editor"
        for m in owner.request("GET", f"/orgs/{org}/members")
    )
    assert owner.invitations(org) == []


def test_nobody_is_added_to_a_personal_workspace(install):
    owner = _api(install, "owner")
    personal = next(o["slug"] for o in owner.get("/orgs").json() if o["personal"])
    emailed = owner.post(f"/orgs/{personal}/invitations", json={"email": "member@admin.test"})
    put = owner.put(f"/orgs/{personal}/members", json={"username": "member", "role": "editor"})
    for refused in (emailed, put):
        assert refused.status_code == 400 and "exactly one member" in refused.text, refused.text
    members = owner.get(f"/orgs/{personal}/members").json()
    assert [m["username"] for m in members] == ["owner"]


def test_only_an_owner_invites(install):
    owner = _api(install, "owner")
    org = owner.post("/orgs", json={"name": "Owners Only"}).json()["slug"]
    owner.put(f"/orgs/{org}/members", json={"username": "member", "role": "editor"})
    assert _api(install, "member").post(f"/orgs/{org}/invitations", json={}).status_code == 403
    assert _api(install, "boss").post(f"/orgs/{org}/invitations", json={}).status_code == 404


# ----------------------------------------------------------------- sign-up policy
def _register(url: str, name: str, invite: str = "") -> httpx.Response:
    return httpx.post(
        f"{url}/auth/register",
        data={
            "first_name": "P",
            "last_name": "Q",
            "username": name,
            "email": f"{name}@policy.test",
            "password": "pw-long-enough",
            "invite": invite,
        },
    )


def test_the_sign_up_policy_is_enforced_on_register(install):
    from visiofirm import Client

    admin = Client(install["url"], api_key=install["keys"]["boss"]).admin
    owner = Client(install["url"], api_key=install["keys"]["owner"])
    org = owner.request("POST", "/orgs", json={"name": "Policy Lab"})["slug"]
    try:
        assert admin.set_signup("invite").signup.mode == "invite"
        assert "needs+an+invitation" in _register(install["url"], "uninvited").headers["location"].replace(
            "%20", "+"
        )
        assert "needs an invitation" in httpx.get(f"{install['url']}/auth/register").text
        token = owner.invite(org).link.split("/auth/invite/")[1]
        assert "Policy%20Lab" in _register(install["url"], "invited", token).headers["location"]

        admin.set_signup("closed")
        assert "closed" in _register(install["url"], "closedout").headers["location"]
        # Closed means closed: an invitation link does not open it.
        refused = _register(install["url"], "closedinvited", token).headers["location"]
        assert "closed" in refused and "Policy" not in refused
    finally:
        admin.set_signup("open")
    assert "Your+account+is+ready" in _register(install["url"], "opened").headers["location"].replace(
        "%20", "+"
    )
    assert any(e.action == "settings.signup" for e in admin.audit(search="settings"))


def test_required_two_factor_sends_a_browser_to_set_it_up(install):
    import pyotp

    from visiofirm import Client
    from visiofirm.accounts import tokens, twofactor
    from visiofirm.errors import TwoFactorRequired

    # The administrator has it, so their key keeps working under the rule.
    boss_id = install["ids"]["boss"]
    twofactor.confirm(boss_id, pyotp.TOTP(twofactor.begin(boss_id, "boss@admin.test").secret).now())
    admin = Client(install["url"], api_key=install["keys"]["boss"]).admin
    browser = _browser(install, "owner")
    admin.set_signup("open", require_two_factor=True)
    try:
        page = browser.get("/dashboard/")
        assert page.status_code == 303 and page.headers["location"].startswith("/settings/security")
        assert browser.get("/settings/security").status_code == 200
        refused = browser.get("/api/v1/orgs")
        assert refused.status_code == 403 and refused.json()["error"] == "two_factor_required"
        assert browser.get("/api/v1/me/2fa").status_code == 200
        assert browser.get("/api/v1/me/tokens").status_code == 403
        assert browser.post("/api/v1/me/tokens", json={"name": "skip it"}).status_code == 403
        # Keys and tokens made before the rule are held to it too, and say why.
        keyed = _api(install, "owner").get("/orgs")
        assert keyed.status_code == 403 and keyed.json()["error"] == "two_factor_required"
        raw, _ = tokens.create(install["ids"]["owner"], "old script")
        assert _api(install, token=raw).get("/orgs").json()["error"] == "two_factor_required"
        with pytest.raises(TwoFactorRequired, match="Settings > Security"):
            Client(install["url"], api_key=install["keys"]["owner"]).projects()
        assert any("two-step sign-in this install requires" in a for a in admin.overview().attention)
    finally:
        admin.set_signup("open", require_two_factor=False)
        twofactor.disable(boss_id)
    assert browser.get("/dashboard/").status_code == 200
    assert _api(install, "owner").get("/orgs").status_code == 200


# ------------------------------------------------------------------ workspaces
def test_the_dashboard_filters_by_the_remembered_workspace(install):
    owner = _browser(install, "owner")
    api = _api(install, "owner")
    org = api.post("/orgs", json={"name": "Switch Lab"}).json()["slug"]
    api.post(
        "/projects", json={"name": "InSwitch", "setup_type": "Bounding Box", "classes": ["a"], "org": org}
    )
    api.post("/projects", json={"name": "OutSwitch", "setup_type": "Bounding Box", "classes": ["a"]})

    everything = owner.get("/dashboard/?workspace=all").text
    assert 'data-project="InSwitch"' in everything and 'data-project="OutSwitch"' in everything
    assert f'data-emblem="{org}"' in everything  # each card tagged with its workspace

    chosen = owner.get(f"/dashboard/?workspace={org}").text
    assert 'data-project="InSwitch"' in chosen and 'data-project="OutSwitch"' not in chosen
    assert 'id="ws-banner"' in chosen and 'id="ws-invite"' in chosen
    # Remembered in the account's preferences, not only this browser.
    assert api.get("/me/preferences").json()["workspace"] == org
    assert 'data-project="OutSwitch"' not in owner.get("/dashboard/").text
    api.patch("/me/preferences", json={"workspace": None})


def test_an_owner_sets_a_logo_and_members_see_it(install):
    api = _api(install, "owner")
    org = api.post("/orgs", json={"name": "Logo Lab"}).json()["slug"]
    picture = io.BytesIO()
    Image.new("RGB", (400, 300), "teal").save(picture, format="JPEG")
    out = api.put(f"/orgs/{org}/logo", files={"file": ("logo.jpg", picture.getvalue(), "image/jpeg")}).json()
    assert out["logo_url"].startswith(f"/api/v1/orgs/{org}/logo")
    logo = api.get(out["logo_url"].removeprefix("/api/v1"))
    assert logo.headers["content-type"] == "image/png" and Image.open(io.BytesIO(logo.content)).size == (
        256,
        256,
    )
    assert _api(install, "boss").get(f"/orgs/{org}/logo").status_code == 404
    bad = api.put(f"/orgs/{org}/logo", files={"file": ("x.png", b"not an image", "image/png")})
    assert bad.status_code == 400
    # A few bytes claiming 400 million pixels: refused from the header, not decoded.
    for width in (20_000, 5_000):
        bomb = api.put(f"/orgs/{org}/logo", files={"file": ("x.png", claimed_png(width, width), "image/png")})
        assert bomb.status_code == 400, bomb.text
    assert api.delete(f"/orgs/{org}/logo").json()["logo_url"] is None
