"""Time tracking and analytics, over the API, the SDK and the agent tools."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import analytics_fixtures
import pytest
from analytics_fixtures import (
    _by_filter,
    _png,
    _wait_job,
)
from live_server import serving

api = analytics_fixtures.api
rich = analytics_fixtures.rich

pytestmark = pytest.mark.slow


# ---------------------------------------------------------- time & analytics
def test_time_tracking_and_analytics(api, rich):
    c = api["client"]
    p = rich["name"]
    today = datetime.now(UTC).date().isoformat()
    response = c.get(
        f"/projects/{p}/analytics", params={"from": today, "to": today}, headers=api["owner_headers"]
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["project"] == p and data["from_date"] == today and data["by_day"][0]["day"] == today
    owner = next(person for person in data["people"] if person["username"] == api["owner"])
    mate = next(person for person in data["people"] if person["username"] == api["mate"])
    assert owner["images"] == 3 and owner["objects"] == 4, owner
    assert mate["images"] == 3 and mate["objects"] == 3, mate
    assert owner["time_seconds"] == 30.5 and owner["time_per_image"] == 10.17
    assert mate["time_seconds"] == 5.0
    assert owner["predictions_accepted"] == 1 and owner["predictions_rejected"] == 1
    assert owner["accept_rate"] == 0.5
    assert owner["reviews_accepted"] == 2 and owner["reviews_rejected"] == 0
    assert mate["reviews_accepted"] == 2 and mate["reviews_rejected"] == 1
    assert owner["agreement"] == 1.0 and owner["accuracy"] == 1.0
    assert mate["agreement"] == 1.0 and mate["accuracy"] == 1.0

    totals = data["totals"]
    assert totals["images"] == 7 and totals["annotated_images"] == 5 and totals["reviewed_images"] == 4
    assert totals["objects"] == 7
    assert totals["time_seconds"] == 35.5 and totals["time_per_image"] == 7.1
    assert totals["predictions_accepted"] == 1 and totals["predictions_rejected"] == 1
    assert totals["accept_rate"] == 0.5 and totals["agreement"] == 1.0
    day = data["by_day"][0]
    assert day["images"] == 5 and day["objects"] == 5 and day["time_seconds"] == 35.5
    assert day["reviewed"] == 4 and day["predictions_accepted"] == 1 and day["predictions_rejected"] == 1

    csv_response = c.get(f"/projects/{p}/analytics", params={"from": today, "to": today, "format": "csv"})
    assert csv_response.status_code == 200 and csv_response.headers["content-type"].startswith("text/csv")
    lines = csv_response.text.strip().splitlines()
    assert lines[0].startswith("section,name,username,day,images,objects,time_seconds")
    assert any(line.startswith("total,") for line in lines)
    assert any(line.startswith("person,") and api["owner"] in line for line in lines)
    assert any(line.startswith("day,,,") and today in line for line in lines)
    bad_range = c.get(f"/projects/{p}/analytics", params={"from": "2026-01-02", "to": "2026-01-01"})
    assert bad_range.status_code == 400

    # Time reporting validates the seconds and the image.
    assert c.post(f"/projects/{p}/images/i0.png/time", json={"seconds": 0}).status_code == 422
    assert c.post(f"/projects/{p}/images/i0.png/time", json={"seconds": 999999}).status_code == 422
    assert c.post(f"/projects/{p}/images/nope.png/time", json={"seconds": 5}).status_code == 404
    recorded = c.post(
        f"/projects/{p}/images/i0.png/time", json={"seconds": 2.25}, headers=api["mate_headers"]
    )
    assert recorded.status_code == 200, recorded.text
    assert recorded.json() == {"image": "i0.png", "recorded": 2.25, "total": 2.25}
    again = c.post(f"/projects/{p}/images/i0.png/time", json={"seconds": 1.75}, headers=api["mate_headers"])
    assert again.json()["total"] == 4.0


def test_an_empty_submitted_pass_counts_as_work(api):
    c = api["client"]
    owner_h = api["owner_headers"]
    name = "AnEmptyPass"
    made = c.post(
        "/projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car"], "org": api["org"]},
        headers=owner_h,
    )
    assert made.status_code == 201, made.text
    uploaded = c.post(
        f"/projects/{name}/images",
        files=[("files", ("e0.png", _png(77), "image/png"))],
        headers=owner_h,
    )
    assert uploaded.status_code in (200, 201), uploaded.text
    created = c.post(f"/projects/{name}/images/e0.png/sets", json={"start": "blank"}, headers=owner_h)
    assert created.status_code == 201, created.text
    saved = c.put(
        f"/projects/{name}/sets/{created.json()['id']}/annotations",
        json={"annotations": [], "submit": True},
        headers=owner_h,
    )
    assert saved.status_code == 200, saved.text
    today = datetime.now(UTC).date().isoformat()
    data = c.get(f"/projects/{name}/analytics", params={"from": today, "to": today}, headers=owner_h).json()
    assert data["totals"]["annotated_images"] == 1 and data["totals"]["objects"] == 0
    person = next(p for p in data["people"] if p["username"] == api["owner"])
    assert person["images"] == 1 and person["objects"] == 0 and person["accuracy"] is None


def test_admin_usage_gains_time_and_accuracy(api, rich):
    c = api["client"]
    from visiofirm.accounts.administrators import admins, set_admins
    from visiofirm.accounts.user import get_user_by_username

    owner_id = get_user_by_username(api["owner"]).id
    before = admins()
    set_admins([owner_id])
    try:
        usage = c.get("/admin/usage", params={"days": 7}, headers=api["owner_headers"])
        assert usage.status_code == 200, usage.text
        body = usage.json()
        assert body["series"] and "seconds" in body["series"][-1] and "accuracy" in body["series"][-1]
        assert any(entry["seconds"] >= 35.5 for entry in body["series"])
        assert "rejected" in body["by_org"][0] and "accuracy" in body["by_org"][0]
        assert any(org["seconds"] >= 35.5 for org in body["by_org"])
    finally:
        set_admins(before)


# ----------------------------------------------------- SDK and agent tools
def test_agent_tools_query_bulk_analytics(api, rich):
    c = api["client"]
    p = rich["name"]
    tools = {tool["name"] for tool in c.get("/agent/tools").json()}
    assert {"query_images", "bulk_images", "project_analytics", "log_time"} <= tools

    def call(name, **arguments):
        response = c.post(f"/agent/tools/{name}", json={"arguments": arguments}, headers=api["owner_headers"])
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload.get("structuredContent") is not None:
            return payload["structuredContent"]
        return json.loads(payload["content"][0]["text"])

    data = call(
        "query_images",
        project=p,
        filter={
            "op": "and",
            "rules": [{"key": "class", "value": "car"}, {"key": "confidence", "op": "gte", "value": 0.5}],
        },
        order="-uncertainty",
    )
    assert data["total"] == 1 and data["items"][0]["image"] == "i3.png"

    logged_data = call("log_time", project=p, image="i4.png", seconds=4.5)
    assert logged_data["recorded"] == 4.5

    analytics_data = call("project_analytics", project=p, days=7)
    assert analytics_data["project"] == p and analytics_data["people"]

    # Bulk on a separate small project; destructive actions need confirm.
    name = "AnTools"
    made = c.post(
        "/projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car"], "org": api["org"]},
        headers=api["owner_headers"],
    )
    assert made.status_code == 201, made.text
    uploaded_tool = c.post(
        f"/projects/{name}/images",
        files=[("files", ("t0.png", _png(90), "image/png"))],
        headers=api["owner_headers"],
    )
    assert uploaded_tool.status_code in (200, 201), uploaded_tool.text
    dry_data = call("bulk_images", project=name, action="delete", images=["t0.png"])
    assert dry_data["requires_confirmation"] is True and dry_data["would_affect"] == 1
    assert c.get(f"/projects/{name}/images/counts", headers=api["owner_headers"]).json()["total"] == 1
    nobody = {"key": "status", "op": "in", "value": []}
    assert call("bulk_images", project=name, action="delete", filter=nobody)["would_affect"] == 0
    started = call("bulk_images", project=name, action="split", split="test", images=["t0.png"])
    assert _wait_job(c, started["job_id"])["state"] == "completed"
    assert _by_filter(c, name, {"key": "split", "op": "eq", "value": "test"}) == ["t0.png"]


def test_sdk_sync_and_async_analytics(tmp_path):
    import asyncio

    import visiofirm
    from visiofirm import AsyncClient, Client
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"ansdk{uuid.uuid4().hex[:6]}"
    create_user("Sdk", "Analytics", username, f"{username}@sdk.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with serving(visiofirm.create_app()) as url:
        vf = Client(url, api_key=key)
        folder = tmp_path / "imgs"
        folder.mkdir()
        for index in range(3):
            (folder / f"s{index}.png").write_bytes(_png(50 + index))
        project = vf.create_project(
            f"AnSdk{uuid.uuid4().hex[:5]}", setup_type="Bounding Box", classes=["car"], files=[folder]
        )
        assert project.image_counts().total == 3
        images = project.images(
            where={"filter": {"key": "filename", "op": "contains", "value": "s"}}, order="-updated"
        ).list()
        assert len(images) == 3
        job = project.bulk("split", split="val", filter={"key": "filename", "op": "contains", "value": "s1"})
        status = job.wait(timeout=20)
        assert status.state == "completed" and status.result["updated"] == 1
        assert [image.split for image in project.images(where={"split": "val"}).list()] == ["val"]
        logged = project.log_time("s0.png", 12.5)
        assert logged.recorded == 12.5 and logged.total == 12.5
        analytics = project.analytics(days=7)
        assert analytics.project == project.name and analytics.totals.time_seconds == 12.5
        assert any(person.time_seconds == 12.5 for person in analytics.people)
        csv_text = project.analytics(days=7, format="csv")
        assert isinstance(csv_text, str) and csv_text.startswith("section,")

        async def async_checks():
            async with AsyncClient(url, api_key=key) as client:
                ap = await client.project(project.name)
                found = await ap.images(where={"split": "val"}).list()
                assert [image.filename for image in found] == ["s1.png"]
                ajob = await ap.bulk("split", split="test", images=["s2.png"])
                astatus = await ajob.wait(timeout=20)
                assert astatus.state == "completed"
                alogged = await ap.log_time("s1.png", 4.0)
                assert alogged.recorded == 4.0
                astats = await ap.analytics(days=7)
                assert astats.totals.time_seconds == 16.5
                acsv = await ap.analytics(days=7, format="csv")
                assert isinstance(acsv, str) and "total," in acsv

        asyncio.run(async_checks())
        vf.close()
