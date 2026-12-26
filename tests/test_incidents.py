"""Request ids, structured logs, incidents and who may read them, the bundle and the exporters."""

from __future__ import annotations

import json
import sys
import types
import zipfile
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from tests import incident_server
from tests.incident_server import LEAKY, SECRET_TOKEN, api_of

pytestmark = pytest.mark.slow
install, crash = incident_server.install, incident_server.crash


def test_fingerprints_group_by_place_not_by_message():
    from visiofirm.observability.incidents.fingerprints import fingerprint

    frames = ["visiofirm/api/v1/admin.py:storage"]
    one = fingerprint("server", "RuntimeError", "GET /api/v1/admin/storage", frames, "first message 1")
    assert one == fingerprint("server", "RuntimeError", "GET /api/v1/admin/storage", frames, "other text 2")
    assert one != fingerprint("server", "RuntimeError", "GET /api/v1/admin/live", frames, "first message 1")
    # Without frames of our own, the message's shape decides; numbers and quoted values do not.
    bare = fingerprint("browser", "Error", "page /", [], "id 12 'Cars' failed")
    assert bare == fingerprint("browser", "Error", "page /", [], "id 99 'Vans' failed")


def test_every_response_carries_a_request_id_and_errors_quote_it(install):
    api = api_of(install)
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
    api_of(install).get("/projects/nowhere-to-be-found", headers={"X-Request-ID": "log-line-0042"})
    lines = (cache_dir / "logs" / "visiofirm.jsonl").read_text(encoding="utf-8").splitlines()
    found = [json.loads(line) for line in lines if "log-line-0042" in line]
    assert found and found[0]["request_id"] == "log-line-0042" and found[0]["level"] == "WARNING"
    assert {"ts", "logger", "message"} <= set(found[0])
    assert not list((cache_dir / "logs").glob("VisioFirm_session_*.json"))


def test_an_unexpected_error_becomes_one_redacted_incident(install, crash):
    api = api_of(install)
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

    api = api_of(install)
    before = {i["id"] for i in api.get("/admin/incidents", params={"limit": 1000}).json()}
    assert api.get("/projects/missing-one").status_code == 404
    assert api_of(install, "reporter").get("/admin/overview").status_code == 403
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

    api = api_of(install)
    incident = api.get("/admin/storage").json()["incident"]
    assert (
        api.patch(f"/admin/incidents/{incident}", json={"status": "resolved"}).json()["status"] == "resolved"
    )
    api.get("/admin/storage")
    assert api.get(f"/admin/incidents/{incident}").json()["status"] == "resolved", (
        "same release: still resolved"
    )
    monkeypatch.setattr("visiofirm.observability.incidents.recording.__version__", "99.0.0")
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

    api = api_of(install)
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
    api = api_of(install)
    incident = api.get("/admin/storage").json()["incident"]
    issue = api.get(f"/admin/incidents/{incident}/github-issue").json()
    text = issue["title"] + issue["body"] + issue["url"]
    for leaked in ("bob@example.com", SECRET_TOKEN, "street_042", str(cache_dir)):
        assert leaked not in text, leaked
    assert "<file>.jpg" in issue["body"] and f"Incident `{incident}`" in issue["body"]
    assert issue["url"].startswith("https://github.com/OschAI/VisioFirm/issues/new?")


def test_the_summary_counts_what_the_page_shows(install, crash):
    api = api_of(install)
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
    member = api_of(install, "reporter")
    for path in (
        "/admin/incidents",
        "/admin/incidents/summary",
        "/admin/incidents/settings",
        "/admin/support-bundle",
    ):
        refused = member.get(path)
        assert refused.status_code == 403 and refused.json()["error"] == "admin_required", path


def test_incident_tools_are_for_administrators(install, crash):
    from visiofirm.accounts.user import signed_in
    from visiofirm.agent import tools
    from visiofirm.db.users import get_account_store

    api_of(install).get("/admin/storage")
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

    incident = api_of(install).get("/admin/storage").json()["incident"]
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
    assert main(["incidents", "show", *server]) == 2

    monkeypatch.setenv("VISIOFIRM_TOKEN", install["keys"]["reporter"])
    assert main(["incidents", "list", *server]) == 1


def test_the_support_bundle_is_redacted(install, crash, tmp_path, cache_dir, monkeypatch):
    from visiofirm import Client
    from visiofirm.cli import main

    api_of(install).get("/admin/storage")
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


def test_sentry_is_off_until_configured_and_scrubs_what_it_sends(monkeypatch):
    from visiofirm.observability import exporters
    from visiofirm.schemas.incidents import Exporters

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
    from visiofirm.schemas.incidents import Exporters

    monkeypatch.setattr(exporters, "STATE", Exporters(sentry=False, opentelemetry=False))
    monkeypatch.setitem(sys.modules, "sentry_sdk", None)
    monkeypatch.setitem(sys.modules, "opentelemetry.sdk.trace", None)
    exporters._sentry("https://public@sentry.example/1")
    exporters._opentelemetry(None)
    assert exporters.STATE == Exporters(sentry=False, opentelemetry=False)
    assert exporters.current_trace_id() is None


def test_the_console_has_an_incidents_section_with_a_badge(install, crash):
    api = api_of(install)
    api.get("/admin/storage")
    browser = httpx.Client(base_url=install["url"])
    assert (
        browser.post("/auth/login", data={"identifier": "triager", "password": "pw-long-enough"}).status_code
        == 303
    )
    page = browser.get("/admin/incidents")
    assert page.status_code == 200 and 'data-section="incidents"' in page.text
    assert 'id="incidents-badge"' in page.text and "/static/dist/signedIn-" in page.text
