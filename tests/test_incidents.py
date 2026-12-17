"""Error tracing: request ids, structured logs, incidents from the server, jobs, agents and browsers,
the admin API over it, the SDK, the CLI, the agent tools, the support bundle and the exporters."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import types
import zipfile
from datetime import UTC, datetime, timedelta

import httpx
import pytest

SECRET_TOKEN = "vfp_abcdefghijklmnopqrstuvwxyz"
LEAKY = f"disk exploded for bob@example.com token={SECRET_TOKEN} on street_042.jpg"


@pytest.fixture(scope="module")
def install():
    """An administrator and a member, on a live server, so the SDK and the CLI are tested over HTTP."""
    import uvicorn

    import visiofirm
    from visiofirm.admin import admins, set_admins
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys, ids = {}, {}
    for name in ("triager", "reporter", "flooder"):
        create_user("In", "Cident", name, f"{name}@incidents.test", "pw-long-enough", "acme")
        ids[name] = get_user_by_username(name).id
        keys[name] = generate_api_key(ids[name])
    before = admins()
    set_admins([*before, ids["triager"]])
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="critical")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield {"url": url, "keys": keys, "ids": ids}
    server.should_exit = True
    thread.join(timeout=10)
    set_admins(before)


def _api(install, user: str = "triager") -> httpx.Client:
    return httpx.Client(
        base_url=f"{install['url']}/api/v1",
        headers={"Authorization": f"Bearer {install['keys'][user]}"},
        timeout=60,
        limits=httpx.Limits(max_keepalive_connections=0),  # a 500 makes uvicorn close the connection
    )


@pytest.fixture
def crash(monkeypatch):
    """Make GET /admin/storage fail the way a bug does."""
    from visiofirm.services import administration

    def broken(*_args, **_kwargs):
        raise RuntimeError(LEAKY)

    monkeypatch.setattr(administration, "storage", broken)


# ------------------------------------------------------------- redaction
def test_redact_takes_out_secrets_and_e_mails():
    from visiofirm.observability.redact import redact, redact_public

    text = (
        f"Bearer abc.def.ghi {SECRET_TOKEN} password=hunter2 'api_key': 'sk-1234567890abcdefghij' "
        "postgresql+psycopg://vf:s3cret@db/vf ada@lab.example.org eyJhbGciOi.eyJzdWIiOiIx.c2lnbmF0dXJl"
    )
    clean = redact(text)
    for secret in (
        "abc.def.ghi",
        SECRET_TOKEN,
        "hunter2",
        "sk-1234567890",
        "s3cret",
        "ada@lab",
        "eyJhbGciOi",
    ):
        assert secret not in clean, (secret, clean)
    assert "<email>" in clean and "<credentials>@db/vf" in clean

    # Compound key names, a password-only Redis URL, and what drivers and pydantic echo back.
    echoed = redact(
        "access_token=abc123 client_secret: 'zz9' token_id=5 redis://:s3cret@cache:6379/0\n"
        "[SQL: SELECT * FROM users WHERE sid = ?]\n[parameters: ('sid-42', '[x]')]\n"
        "(Background on this error at: https://sqlalche.me/e/20/e3q8)\n"
        "Input should be a valid integer [type=int_parsing, input_value='hunter2', input_type=str]"
    )
    for secret in ("abc123", "zz9", "s3cret", "sid-42", "hunter2"):
        assert secret not in echoed, (secret, echoed)
    assert "token_id=5" in echoed and "[SQL: SELECT * FROM users WHERE sid = ?]" in echoed

    from pathlib import Path

    public = redact_public(
        f"/srv/cache/projects/Cars/frame_0001.png at {Path.home()}/x.py and "
        "/usr/lib/python3/site-packages/torch/nn.py",
        Path("/srv/cache"),
    )
    assert public == "<cache>/projects/Cars/<file>.png at ~/x.py and torch/nn.py", public
    # Another account's home, as a server run under a service account shows it.
    assert redact_public('File "/home/alice/vf/x.py" or C:\\Users\\bob\\vf') == 'File "~/vf/x.py" or ~\\vf'


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (r"C:\Users\Ada Lovelace\AppData\Local\vf\x.py", r"~\AppData\Local\vf\x.py"),
        (r"c:\users\ada\vf", r"~\vf"),
        ("C:/Users/Ada Lovelace/vf", "~/vf"),
        (r'{"path": "C:\\Users\\Ada Lovelace\\vf"}', r'{"path": "~\\vf"}'),
        (r"\\server\Users\ada\vf", r"\\server~\vf"),
        (r"C:\Users\ada", "~"),
        ("GET /api/v1/admin/users/12", "GET /api/v1/admin/users/12"),
    ],
)
def test_a_windows_user_name_does_not_leave_the_install(text: str, shown: str) -> None:
    from visiofirm.observability.redact import redact_public

    assert redact_public(text) == shown


def test_the_cache_folder_is_hidden_however_it_is_written(tmp_path) -> None:
    from pathlib import PureWindowsPath

    from visiofirm.observability.redact import _written, redact_public

    cache = _written(PureWindowsPath(r"D:\data\VisioFirm"))
    for text in (r"D:\data\VisioFirm\logs", "d:/data/visiofirm/logs", r"D:\\data\\VisioFirm\\logs"):
        assert cache.sub("<cache>", text).startswith("<cache>") and "data" not in cache.sub("<cache>", text)
    # Media are stored under the resolved folder, which a link or a short Windows name does not show.
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    link.symlink_to(real, target_is_directory=True)
    assert (
        redact_public(f"{real.resolve()}/projects and {link}/logs", link)
        == "<cache>/projects and <cache>/logs"
    )


def test_fingerprints_group_by_place_not_by_message():
    from visiofirm.observability.incidents import _browser_frames, fingerprint

    frames = ["visiofirm/api/v1/admin.py:storage"]
    one = fingerprint("server", "RuntimeError", "GET /api/v1/admin/storage", frames, "first message 1")
    assert one == fingerprint("server", "RuntimeError", "GET /api/v1/admin/storage", frames, "other text 2")
    assert one != fingerprint("server", "RuntimeError", "GET /api/v1/admin/live", frames, "first message 1")
    # Without frames of our own, the message's shape decides; numbers and quoted values do not.
    bare = fingerprint("browser", "Error", "page /", [], "id 12 'Cars' failed")
    assert bare == fingerprint("browser", "Error", "page /", [], "id 99 'Vans' failed")

    chrome = "TypeError: x\n    at drawBox (http://h:8000/static/js/annotationCore.js:12:3)\n    at http://h:8000/static/js/main.js:4:5"
    firefox = "drawBox@http://h:8000/static/js/annotationCore.js:12:3\n@https://cdn.example/lib.js:1:1"
    assert _browser_frames(chrome) == ["annotationCore.js:drawBox", "main.js:?"]
    assert _browser_frames(firefox) == ["annotationCore.js:drawBox"]


# ------------------------------------------------------------ request ids
def test_every_response_carries_a_request_id_and_errors_quote_it(install):
    api = _api(install)
    plain = api.get("/health")
    assert len(plain.headers["X-Request-ID"]) == 16
    mine = api.get("/projects/nothing-here", headers={"X-Request-ID": "trace-me-0001"})
    assert mine.status_code == 404
    assert mine.headers["X-Request-ID"] == "trace-me-0001" and mine.json()["request_id"] == "trace-me-0001"
    # Anything but a short token is replaced, so a header cannot write into the logs.
    forged = api.get("/health", headers={"X-Request-ID": "bad id; with spaces"})
    assert forged.headers["X-Request-ID"] != "bad id; with spaces"
    invalid = api.post("/projects", json={"name": 3})
    assert invalid.status_code == 422 and invalid.json()["request_id"] == invalid.headers["X-Request-ID"]


def test_logs_are_json_lines_with_the_request_id(install, cache_dir):
    _api(install).get("/projects/nowhere-to-be-found", headers={"X-Request-ID": "log-line-0042"})
    lines = (cache_dir / "logs" / "visiofirm.jsonl").read_text(encoding="utf-8").splitlines()
    found = [json.loads(line) for line in lines if "log-line-0042" in line]
    assert found and found[0]["request_id"] == "log-line-0042" and found[0]["level"] == "WARNING"
    assert {"ts", "logger", "message"} <= set(found[0])
    assert not list((cache_dir / "logs").glob("VisioFirm_session_*.json"))


# --------------------------------------------------------------- incidents
def test_an_unexpected_error_becomes_one_redacted_incident(install, crash):
    api = _api(install)
    first = api.get("/admin/storage", headers={"X-Request-ID": "crash-number-1"})
    assert first.status_code == 500
    body = first.json()
    assert body["error"] == "internal_error" and body["request_id"] == "crash-number-1"
    assert "Incidents" in body["detail"] and LEAKY not in first.text
    again = api.get("/admin/storage").json()
    assert again["incident"] == body["incident"], "the same bug in the same place is one incident"

    incident = api.get(f"/admin/incidents/{body['incident']}").json()
    assert incident["source"] == "server" and incident["status"] == "open" and incident["count"] >= 2
    assert incident["title"] == "RuntimeError" and incident["culprit"] == "GET /api/v1/admin/storage"
    latest = incident["latest"]
    assert latest["route"] == "/api/v1/admin/storage" and latest["status"] == 500
    assert latest["username"] == "triager" and latest["context"]["channel"] == "api"
    assert latest["duration_ms"] is not None and "visiofirm/api/v1/admin.py" in latest["traceback"].replace(
        "\\", "/"
    )
    for leaked in ("bob@example.com", SECRET_TOKEN):
        assert leaked not in json.dumps(incident)

    events = api.get(f"/admin/incidents/{body['incident']}/events").json()
    assert "crash-number-1" in {e["request_id"] for e in events}
    by_request = api.get("/admin/incidents", params={"q": "crash-number-1"}).json()
    assert [i["id"] for i in by_request] == [body["incident"]]


def test_refusals_are_not_incidents_but_deliberate_5xx_are(install, monkeypatch):
    from visiofirm.errors import StorageFull
    from visiofirm.services import administration

    api = _api(install)
    before = {i["id"] for i in api.get("/admin/incidents", params={"limit": 1000}).json()}
    assert api.get("/projects/missing-one").status_code == 404
    assert _api(install, "reporter").get("/admin/overview").status_code == 403
    assert {i["id"] for i in api.get("/admin/incidents", params={"limit": 1000}).json()} == before

    def full(*_args, **_kwargs):
        raise StorageFull("The disk is full")

    monkeypatch.setattr(administration, "live", full)
    refused = api.get("/admin/live")
    assert refused.status_code == 507 and refused.json()["incident"]
    assert (
        api.get(f"/admin/incidents/{refused.json()['incident']}").json()["title"]
        == "visiofirm.errors.StorageFull"
    )


def test_resolve_ignore_and_reopen_on_a_newer_release(install, crash, monkeypatch):
    import visiofirm

    api = _api(install)
    incident = api.get("/admin/storage").json()["incident"]
    assert (
        api.patch(f"/admin/incidents/{incident}", json={"status": "resolved"}).json()["status"] == "resolved"
    )
    api.get("/admin/storage")
    assert api.get(f"/admin/incidents/{incident}").json()["status"] == "resolved", (
        "same release: still resolved"
    )
    monkeypatch.setattr(visiofirm, "__version__", "99.0.0")
    api.get("/admin/storage")
    reopened = api.get(f"/admin/incidents/{incident}").json()
    assert reopened["status"] == "open" and reopened["release"] == "99.0.0"
    assert api.patch(f"/admin/incidents/{incident}", json={"status": "ignored"}).json()["status"] == "ignored"
    api.get("/admin/storage")
    assert api.get(f"/admin/incidents/{incident}").json()["status"] == "ignored"
    assert api.patch(f"/admin/incidents/{incident}", json={"status": "gone"}).status_code == 422
    assert api.get("/admin/incidents/doesnotexist").status_code == 404
    audit = api.get("/admin/audit", params={"q": "incident"}).json()
    assert any(e["action"] == "admin.incident_status" and e["target"] == incident for e in audit)
    api.patch(f"/admin/incidents/{incident}", json={"status": "open"})


def test_retention_keeps_the_newest_events_and_drops_old_incidents(install, crash):
    from sqlalchemy import update

    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import incident as incident_table

    api = _api(install)
    try:
        assert (
            api.put("/admin/incidents/settings", json={"retention_days": 30, "max_events": 2}).status_code
            == 200
        )
        incident = api.get("/admin/storage").json()["incident"]
        for _ in range(3):
            api.get("/admin/storage")
        assert len(api.get(f"/admin/incidents/{incident}/events").json()) == 2
        assert api.get(f"/admin/incidents/{incident}").json()["count"] >= 4
        assert (
            api.put("/admin/incidents/settings", json={"retention_days": 0, "max_events": 2}).status_code
            == 422
        )

        with transaction() as conn:
            conn.execute(
                update(incident_table)
                .where(incident_table.c.id == incident)
                .values(last_seen=datetime.now(UTC) - timedelta(days=40))
            )
        api.put("/admin/incidents/settings", json={"retention_days": 30, "max_events": 2})
        assert api.get(f"/admin/incidents/{incident}").status_code == 404
    finally:
        api.put("/admin/incidents/settings", json={"retention_days": 90, "max_events": 50})


def test_the_github_issue_is_redacted_for_the_public(install, crash, cache_dir):
    api = _api(install)
    incident = api.get("/admin/storage").json()["incident"]
    issue = api.get(f"/admin/incidents/{incident}/github-issue").json()
    text = issue["title"] + issue["body"] + issue["url"]
    for leaked in ("bob@example.com", SECRET_TOKEN, "street_042", str(cache_dir)):
        assert leaked not in text, leaked
    assert "<file>.jpg" in issue["body"] and f"Incident `{incident}`" in issue["body"]
    assert issue["url"].startswith("https://github.com/OschAI/VisioFirm/issues/new?")


def test_the_summary_counts_what_the_page_shows(install, crash):
    api = _api(install)
    api.get("/admin/storage")
    summary = api.get("/admin/incidents/summary").json()
    kpis = summary["kpis"]
    assert kpis["open"] == summary["by_status"]["open"] >= 1
    assert kpis["events_24h"] >= 1 and kpis["requests_24h"] >= kpis["server_errors_24h"] >= 1
    assert summary["exporters"] == {"sentry": False, "opentelemetry": False}
    assert summary["releases"]
    overview = api.get("/admin/overview", params={"days": 7}).json()
    assert overview["kpis"]["open_incidents"] == kpis["open"]


def test_only_administrators_read_incidents(install):
    member = _api(install, "reporter")
    for path in (
        "/admin/incidents",
        "/admin/incidents/summary",
        "/admin/incidents/settings",
        "/admin/support-bundle",
    ):
        refused = member.get(path)
        assert refused.status_code == 403 and refused.json()["error"] == "admin_required", path


# ----------------------------------------------------------------- browsers
def _report(**overrides):
    return {
        "kind": "error",
        "name": "TypeError",
        "message": "Cannot read properties of undefined (reading 'x') for ada@lab.example",
        "stack": "TypeError: x\n    at drawBox (http://127.0.0.1:9/static/js/annotationCore.js:120:7)",
        "page": "/admin/incidents",
        "breadcrumbs": [
            {
                "ts": "2026-12-16T10:00:00Z",
                "kind": "api",
                "message": "GET /api/v1/projects",
                "status": 200,
                "ms": 12,
            },
            {"ts": "2026-12-16T10:00:02Z", "kind": "action", "message": "edit: moved 2 boxes"},
        ],
        **overrides,
    }


def test_a_browser_error_is_filed_with_its_breadcrumbs(install):
    api = _api(install, "reporter")
    filed = api.post("/client-errors", json=_report())
    assert filed.status_code == 202, filed.text
    incident_id = filed.json()["incident"]
    incident = _api(install).get(f"/admin/incidents/{incident_id}").json()
    assert incident["source"] == "browser" and incident["culprit"] == "page /admin/{section}"
    assert (
        "ada@lab.example" not in json.dumps(incident) and "127.0.0.1:9" not in incident["latest"]["traceback"]
    )
    assert [c["kind"] for c in incident["latest"]["breadcrumbs"]] == ["api", "action"]
    assert incident["latest"]["username"] == "reporter"
    # The same error from the same script is the same incident.
    assert api.post("/client-errors", json=_report(message="other words")).json()["incident"] == incident_id


def test_a_failed_request_adds_the_browsers_breadcrumbs_to_the_servers_incident(install, crash):
    api = _api(install)
    failed = api.get("/admin/storage", headers={"X-Request-ID": "join-me-000001"}).json()
    joined = api.post(
        "/client-errors",
        json=_report(
            kind="http",
            name="HTTP 500",
            message="boom",
            stack=None,
            request_id="join-me-000001",
            method="GET",
            url="/api/v1/admin/storage",
            status=500,
        ),
    ).json()
    assert joined["incident"] == failed["incident"]
    events = api.get(f"/admin/incidents/{failed['incident']}/events").json()
    assert next(e for e in events if e["request_id"] == "join-me-000001")["breadcrumbs"]

    # A 5xx the server never saw is a proxy's: filed as a browser incident on that route.
    gateway = api.post(
        "/client-errors",
        json=_report(
            kind="http",
            name="HTTP 502",
            message="Bad Gateway",
            stack=None,
            request_id="never-seen-0001",
            method="PUT",
            url="/api/v1/projects/Cars/images/a.jpg/annotations",
            status=502,
        ),
    ).json()
    filed = api.get(f"/admin/incidents/{gateway['incident']}").json()
    assert (
        filed["title"] == "HTTP 502"
        and filed["culprit"] == "PUT /api/v1/projects/{name}/images/{filename}/annotations"
    )


def test_browser_reports_are_rate_limited(install):
    api = _api(install, "flooder")
    codes = [api.post("/client-errors", json=_report(message=f"flood {i}")).status_code for i in range(11)]
    assert codes[:10] == [202] * 10 and codes[10] == 429
    assert api.post("/client-errors", json={"kind": "nope"}).status_code in (422, 429)


# -------------------------------------------------------------- jobs, agents
def _wait(job, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while not job.state.is_final and time.monotonic() < deadline:
        time.sleep(0.02)
    return job


def test_a_failed_job_files_an_incident_and_keeps_its_message_safe(install):
    from visiofirm.errors import NotFound
    from visiofirm.observability.incidents import get_incident
    from visiofirm.services.jobs import JOB_FAILED, InProcessJobs

    jobs = InProcessJobs(max_workers=1)
    try:

        def explode(_handle):
            raise MemoryError(f"CUDA out of memory for {SECRET_TOKEN}")

        failed = _wait(jobs.submit("preannotate", "incidents-test-1", explode))
        snapshot = failed.snapshot()
        assert snapshot["state"] == "failed" and snapshot["detail"] == JOB_FAILED
        assert snapshot["error_code"] == "internal_error" and snapshot["incident"]
        incident = get_incident(snapshot["incident"])
        assert incident.source == "job" and incident.culprit == "job preannotate"
        assert (
            incident.latest.context["job_id"] == failed.id and SECRET_TOKEN not in incident.latest.traceback
        )

        def refuse(_handle):
            raise NotFound("No such image", image="x.png")

        refused = _wait(jobs.submit("preannotate", "incidents-test-2", refuse)).snapshot()
        assert refused["detail"] == "No such image" and refused["error_code"] == "not_found"
        assert refused["incident"] is None
    finally:
        jobs.shutdown()


def test_an_agent_tool_that_breaks_files_an_agent_incident(install):
    from visiofirm.agent import tools
    from visiofirm.db.accounts import get_account_store
    from visiofirm.models.user import signed_in
    from visiofirm.observability.incidents import get_incident
    from visiofirm.plugins import registry

    def worse(ctx, args):
        raise ZeroDivisionError("division by zero")

    def provider(ctx):
        return [tools.Tool("incident_probe", "breaks", tools._obj(), worse)]

    registry.tool_providers.append(provider)
    try:
        user = signed_in(get_account_store().by_id(install["ids"]["reporter"]))
        result = tools.call(tools.ToolContext(user=user, session_id="s-1"), "incident_probe", {})
        assert result.is_error and "incident" in result.text
        incident_id = result.text.split("incident ")[1].split(")")[0]
        incident = get_incident(incident_id)
        assert incident.source == "agent" and incident.culprit == "tool incident_probe"
        assert incident.latest.context["tool"] == "incident_probe"
    finally:
        registry.tool_providers.remove(provider)


def test_incident_tools_are_for_administrators(install, crash):
    from visiofirm.agent import tools
    from visiofirm.db.accounts import get_account_store
    from visiofirm.models.user import signed_in

    _api(install).get("/admin/storage")
    boss = signed_in(get_account_store().by_id(install["ids"]["triager"]))
    member = signed_in(get_account_store().by_id(install["ids"]["reporter"]))
    names = {t.name for t in tools.catalogue(tools.ToolContext(user=boss))}
    assert {"list_incidents", "get_incident", "set_incident_status"} <= names
    assert "list_incidents" not in {t.name for t in tools.catalogue(tools.ToolContext(user=member))}

    listed = tools.call(
        tools.ToolContext(user=boss), "list_incidents", {"source": "server", "status": "open"}
    )
    assert not listed.is_error and listed.data["incidents"]
    one = listed.data["incidents"][0]["id"]
    shown = tools.call(tools.ToolContext(user=boss), "get_incident", {"incident": one})
    assert shown.data["id"] == one and "latest" in shown.data
    refused = tools.call(tools.ToolContext(user=member), "get_incident", {"incident": one})
    assert refused.is_error


# ------------------------------------------------------------- SDK and CLI
def test_the_sdk_carries_request_and_incident_ids(install, crash):
    from visiofirm import Client
    from visiofirm.errors import NotFound, VisioFirmError

    vf = Client(install["url"], api_key=install["keys"]["triager"])
    with pytest.raises(VisioFirmError) as failed:
        vf.admin.storage()
    assert failed.value.incident and failed.value.request_id
    with pytest.raises(NotFound) as missing:
        vf.project("not-a-project").detail()
    assert missing.value.request_id and missing.value.incident is None

    found = vf.admin.incidents(status="open", source="server", search=failed.value.request_id)
    assert [i.id for i in found] == [failed.value.incident]
    resolved = found[0].resolve()
    assert resolved.status == "resolved" and resolved.reopen().status == "open"
    assert found[0].events(limit=1)[0].request_id
    assert found[0].github_issue().body
    assert vf.admin.incident(failed.value.incident).latest
    assert vf.admin.incidents_summary().kpis.open >= 1
    assert vf.admin.set_incident_settings(retention_days=60, max_events=20).max_events == 20
    assert vf.admin.incident_settings().retention_days == 60
    vf.admin.set_incident_settings(retention_days=90, max_events=50)


def test_the_cli_lists_shows_and_resolves(install, crash, monkeypatch, capsys, tmp_path):
    from visiofirm.cli import main

    incident = _api(install).get("/admin/storage").json()["incident"]
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.setenv("VISIOFIRM_TOKEN", install["keys"]["triager"])
    server = ["--server", install["url"]]
    assert main(["incidents", "list", *server, "--source", "server", "--json"]) == 0
    assert incident in {i["id"] for i in json.loads(capsys.readouterr().out)}
    assert main(["incidents", "list", *server]) == 0 and incident in capsys.readouterr().out
    assert main(["incidents", "show", incident, *server]) == 0
    assert "RuntimeError" in capsys.readouterr().out
    assert main(["incidents", "resolve", incident, *server]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "resolved"
    assert main(["incidents", "reopen", incident, *server]) == 0
    capsys.readouterr()
    assert main(["incidents", "show", *server]) == 1

    monkeypatch.setenv("VISIOFIRM_TOKEN", install["keys"]["reporter"])
    assert main(["incidents", "list", *server]) == 1


def test_the_support_bundle_is_redacted(install, crash, tmp_path, cache_dir, monkeypatch):
    from visiofirm import Client
    from visiofirm.cli import main

    _api(install).get("/admin/storage")
    local = tmp_path / "local.zip"
    assert main(["support-bundle", "-o", str(local)]) == 0
    remote = Client(install["url"], api_key=install["keys"]["triager"]).admin.support_bundle(
        tmp_path / "remote.zip"
    )
    for path in (local, remote):
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            assert {"README.txt", "about.json", "incidents.json", "logs/visiofirm.jsonl"} <= names
            about = json.loads(archive.read("about.json"))
            assert about["visiofirm"] and about["settings"]["database"] in ("SQLite", "PostgreSQL")
            assert any(i["title"] == "RuntimeError" for i in json.loads(archive.read("incidents.json")))
            everything = b"".join(archive.read(n) for n in names).decode()
            for leaked in ("bob@example.com", SECRET_TOKEN, "street_042", str(cache_dir), "@incidents.test"):
                assert leaked not in everything, (path.name, leaked)


# ----------------------------------------------------------------- exporters
def test_sentry_is_off_until_configured_and_scrubs_what_it_sends(monkeypatch):
    from visiofirm.observability import exporters
    from visiofirm.schemas_incidents import Exporters

    calls = {}
    fake = types.ModuleType("sentry_sdk")
    fake.init = lambda **kwargs: calls.update(kwargs)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake)
    monkeypatch.setattr(exporters, "STATE", Exporters(sentry=False, opentelemetry=False))
    exporters._sentry("https://public@sentry.example/1")
    assert exporters.STATE.sentry and calls["send_default_pii"] is False
    event = {
        "message": f"failed for bob@example.com with {SECRET_TOKEN}",
        "user": {"email": "bob@example.com", "ip_address": "10.0.0.1"},
        "request": {"headers": {"Authorization": "Bearer xyz", "Accept": "json"}},
    }
    sent = calls["before_send"](event, {})
    assert (
        "user" not in sent
        and "bob@example.com" not in json.dumps(sent)
        and SECRET_TOKEN not in json.dumps(sent)
    )
    assert sent["request"]["headers"] == {"Authorization": "<redacted>", "Accept": "json"}


def test_a_variable_without_its_extra_changes_nothing(monkeypatch):
    from visiofirm.observability import exporters
    from visiofirm.schemas_incidents import Exporters

    monkeypatch.setattr(exporters, "STATE", Exporters(sentry=False, opentelemetry=False))
    monkeypatch.setitem(sys.modules, "sentry_sdk", None)
    monkeypatch.setitem(sys.modules, "opentelemetry.sdk.trace", None)
    exporters._sentry("https://public@sentry.example/1")
    exporters._opentelemetry(None)
    assert exporters.STATE == Exporters(sentry=False, opentelemetry=False)
    assert exporters.current_trace_id() is None


def test_the_console_has_an_incidents_section_with_a_badge(install, crash):
    api = _api(install)
    api.get("/admin/storage")
    browser = httpx.Client(base_url=install["url"])
    assert (
        browser.post("/auth/login", data={"identifier": "triager", "password": "pw-long-enough"}).status_code
        == 303
    )
    page = browser.get("/admin/incidents")
    assert page.status_code == 200 and 'data-section="incidents"' in page.text
    assert 'id="incidents-badge"' in page.text and "errorReporter.js" in page.text
