"""Days in a person's time zone: the SQL day of a column, analytics, admin usage and the updated filter."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import insert, select, update

from visiofirm.core.days import day_start, zone
from visiofirm.db.days import local_day
from visiofirm.errors import ValidationFailed


def _moments(tz: ZoneInfo | None, first: date, last: date) -> list[datetime]:
    """Every half hour of the period, in UTC."""
    moment, end = day_start(first, tz or UTC), day_start(last + timedelta(days=1), tz or UTC)
    found = []
    while moment < end:
        found.append(moment)
        moment += timedelta(minutes=30)
    return found


@pytest.fixture(scope="module")
def api():
    import visiofirm
    from visiofirm.accounts import administrators
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    suffix = uuid.uuid4().hex[:6]
    name = f"days{suffix}"
    create_user("Day", "Counter", name, f"{name}@days.test", "pw-long-enough", "acme")
    user = get_user_by_username(name)
    administrators.set_admins(sorted({*administrators.admins(), user.id}))
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = str(client.base_url) + "/api/v1"
        client.headers["Authorization"] = f"Bearer {generate_api_key(user.id)}"
        org = client.post("/orgs", json={"name": f"Days {suffix}"}).json()["slug"]
        yield client, user.id, org


def _project(client: TestClient, org: str) -> str:
    name = f"days-{uuid.uuid4().hex[:8]}"
    made = client.post(
        "/projects", json={"name": name, "setup_type": "Bounding Box", "classes": ["car"], "org": org}
    )
    assert made.status_code == 201, made.text
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24)).save(buffer, format="PNG")
    sent = client.post(
        f"/projects/{name}/images", files=[("files", ("a.png", buffer.getvalue(), "image/png"))]
    )
    assert sent.status_code in (200, 201), sent.text
    return name


def _project_id(project: str) -> int:
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository

    return ProjectRepository.open(project_root(project)).project_id


def _log_time(project: str, user_id: int, moments: list[datetime]) -> None:
    """One second of active time at each moment."""
    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import annotation_time, image

    project_id = _project_id(project)
    with transaction() as conn:
        image_id = conn.execute(select(image.c.id).where(image.c.project_id == project_id)).scalar_one()
        conn.execute(
            insert(annotation_time),
            [
                {
                    "project_id": project_id,
                    "image_id": image_id,
                    "user_id": user_id,
                    "seconds": 1.0,
                    "started_at": moment,
                }
                for moment in moments
            ],
        )


@pytest.mark.parametrize(
    ("name", "first", "last", "hours"),
    [
        ("UTC", date(2026, 3, 28), date(2026, 3, 30), [24, 24, 24]),
        ("Europe/Paris", date(2026, 3, 28), date(2026, 3, 30), [24, 23, 24]),
        ("Europe/Paris", date(2026, 10, 24), date(2026, 10, 26), [24, 25, 24]),
        ("America/New_York", date(2026, 3, 7), date(2026, 3, 9), [24, 23, 24]),
        ("Asia/Kolkata", date(2026, 3, 28), date(2026, 3, 29), [24, 24]),
        ("Pacific/Pago_Pago", date(2026, 3, 28), date(2026, 3, 29), [24, 24]),
        ("Pacific/Kiritimati", date(2026, 3, 28), date(2026, 3, 29), [24, 24]),
        # Clocks that change at midnight, and by half an hour.
        ("America/Havana", date(2026, 3, 7), date(2026, 3, 9), [24, 23, 24]),
        ("Australia/Lord_Howe", date(2026, 4, 4), date(2026, 4, 6), [24, 24.5, 24]),
    ],
)
def test_analytics_days_are_those_of_the_zone(api, name, first, last, hours):
    client, user_id, org = api
    project = _project(client, org)
    tz = zone(name)
    moments = _moments(tz, first, last)
    outside = [moments[0] - timedelta(seconds=1), moments[-1] + timedelta(minutes=30)]
    _log_time(project, user_id, [*moments, *outside])
    found = client.get(
        f"/projects/{project}/analytics", params={"from": str(first), "to": str(last), "tz": name}
    )
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["tz"] == name
    assert [day["time_seconds"] / 2 for day in body["by_day"]] == hours
    assert body["totals"]["time_seconds"] == len(moments)


def test_a_period_over_many_clock_changes_matches_python(api):
    """Both databases put every moment of two years on the day Python does."""
    from visiofirm.db.engine import connection
    from visiofirm.db.tables import annotation_time

    client, user_id, org = api
    project = _project(client, org)
    tz = ZoneInfo("America/Santiago")
    start, end = day_start(date(2025, 1, 1), tz), day_start(date(2027, 1, 1), tz)
    moments = [start + timedelta(minutes=47 * i) for i in range(int((end - start) / timedelta(minutes=47)))]
    _log_time(project, user_id, moments)
    project_id = _project_id(project)
    with connection() as conn:
        rows = conn.execute(
            select(
                annotation_time.c.started_at, local_day(annotation_time.c.started_at, start, end, tz)
            ).where(annotation_time.c.project_id == project_id)
        ).all()
    assert len(rows) == len(moments)
    for moment, day in rows:
        aware = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
        assert str(day) == aware.astimezone(tz).date().isoformat(), aware


@pytest.mark.parametrize("name", ["Pacific/Pago_Pago", "UTC", "Pacific/Kiritimati"])
def test_today_is_the_persons_today(api, name):
    client, user_id, org = api
    project = _project(client, org)
    _log_time(project, user_id, [datetime.now(UTC)])
    today = datetime.now(zone(name)).date().isoformat()
    body = client.get(f"/projects/{project}/analytics", params={"days": 1, "tz": name}).json()
    assert (body["from_date"], body["to_date"]) == (today, today)
    assert body["by_day"][0]["time_seconds"] == 1
    for usage in (
        client.get("/admin/usage", params={"days": 2, "org": org, "tz": name}).json(),
        client.get("/admin/overview", params={"days": 2, "tz": name}).json()["usage"],
    ):
        assert usage["tz"] == name
        assert [day["day"] for day in usage["series"]][-1] == today
        assert usage["series"][-1]["seconds"] >= 1


def test_admin_usage_counts_whole_days_only(api):
    """Work before the first day shown is in neither the days nor the totals."""
    client, user_id, org = api
    made = client.post("/orgs", json={"name": f"Whole {uuid.uuid4().hex[:6]}"}).json()["slug"]
    project = _project(client, made)
    first = datetime.now(UTC).date() - timedelta(days=1)
    _log_time(project, user_id, [day_start(first, UTC), day_start(first, UTC) - timedelta(seconds=1)])
    usage = client.get("/admin/usage", params={"days": 2, "org": made}).json()
    assert [day["seconds"] for day in usage["series"]] == [1, 0]
    assert usage["by_org"][0]["seconds"] == 1


def test_the_updated_filter_reads_its_days_in_its_zone(api):
    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import image

    client, _user_id, org = api
    project = _project(client, org)
    project_id = _project_id(project)
    with transaction() as conn:
        conn.execute(
            update(image)
            .where(image.c.project_id == project_id)
            .values(updated_at=datetime(2026, 3, 29, 22, 30, tzinfo=UTC))
        )

    def matches(value: object, op: str = "between", **rule: str) -> int:
        tree = {"key": "updated", "op": op, "value": value, **rule}
        page = client.post(
            f"/projects/{project}/images/bulk", json={"action": "split", "split": "a", "filter": tree}
        )
        assert page.status_code == 202, page.text
        job = client.get(f"/jobs/{page.json()['id']}").json()
        while job["state"] not in ("completed", "failed"):
            job = client.get(f"/jobs/{job['id']}").json()
        return job["result"]["updated"]

    day = ["2026-03-29", "2026-03-29"]
    after = ["2026-03-30", "2026-03-30"]
    assert (matches(day), matches(after)) == (1, 0)
    assert (matches(day, tz="Europe/Paris"), matches(after, tz="Europe/Paris")) == (0, 1)
    assert matches("2026-03-29", op="lte", tz="Europe/Paris") == 0
    assert matches("2026-03-30T00:30", op="gte", tz="Europe/Paris") == 1
    assert matches("2026-03-30T00:31", op="gte", tz="Europe/Paris") == 0


@pytest.mark.parametrize("name", ["Mars/Olympus", "../../etc/passwd", "/etc/passwd", "Europe", "a\x00b"])
def test_an_unknown_zone_is_refused(api, name):
    client, _user_id, org = api
    with pytest.raises(ValidationFailed):
        zone(name)
    project = _project(client, org)
    assert client.get(f"/projects/{project}/analytics", params={"tz": name}).status_code == 400
    assert client.get("/admin/usage", params={"tz": name}).status_code == 400
