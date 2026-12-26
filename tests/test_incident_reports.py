"""Incidents that browsers, jobs and agents report."""

from __future__ import annotations

import json
import time

import pytest

from tests import incident_server
from tests.incident_server import SECRET_TOKEN, api_of

pytestmark = pytest.mark.slow
install, crash = incident_server.install, incident_server.crash


def _report(**overrides):
    return {
        "kind": "error",
        "name": "TypeError",
        "message": "Cannot read properties of undefined (reading 'x') for ada@lab.example",
        "stack": "TypeError: x\n    at drawBox (http://127.0.0.1:9/static/dist/main-AAAAAAAA.js:120:7)",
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
    api = api_of(install, "reporter")
    filed = api.post("/client-errors", json=_report())
    assert filed.status_code == 202, filed.text
    incident_id = filed.json()["incident"]
    incident = api_of(install).get(f"/admin/incidents/{incident_id}").json()
    assert incident["source"] == "browser" and incident["culprit"] == "page /admin/{section}"
    assert (
        "ada@lab.example" not in json.dumps(incident) and "127.0.0.1:9" not in incident["latest"]["traceback"]
    )
    assert [c["kind"] for c in incident["latest"]["breadcrumbs"]] == ["api", "action"]
    assert incident["latest"]["username"] == "reporter"
    # The same error from the same script is the same incident.
    assert api.post("/client-errors", json=_report(message="other words")).json()["incident"] == incident_id


def test_a_failed_request_adds_the_browsers_breadcrumbs_to_the_servers_incident(install, crash):
    api = api_of(install)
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
    api = api_of(install, "flooder")
    codes = [api.post("/client-errors", json=_report(message=f"flood {i}")).status_code for i in range(11)]
    assert codes[:10] == [202] * 10 and codes[10] == 429
    assert api.post("/client-errors", json={"kind": "nope"}).status_code in (422, 429)


def _wait(job, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while not job.state.is_final and time.monotonic() < deadline:
        time.sleep(0.02)
    return job


def test_a_failed_job_files_an_incident_and_keeps_its_message_safe(install):
    from visiofirm.errors import NotFound
    from visiofirm.observability.incidents.reading import get_incident
    from visiofirm.services.job_running import JOB_FAILED
    from visiofirm.services.local_jobs import InProcessJobs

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
    from visiofirm.accounts.user import signed_in
    from visiofirm.agent import tools
    from visiofirm.db.users import get_account_store
    from visiofirm.observability.incidents.reading import get_incident
    from visiofirm.plugins import registry

    def worse(ctx, args):
        raise ZeroDivisionError("division by zero")

    def provider(ctx):
        return [tools.Tool("incident_probe", "breaks", {"type": "object", "properties": {}}, worse)]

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
