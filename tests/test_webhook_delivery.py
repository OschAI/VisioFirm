"""How webhook deliveries are sent: on threads of their own, put off rather than slept
through, once per attempt whatever the number of processes, and after a restart."""

from __future__ import annotations

import socket
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from tests import test_webhooks
from tests.test_webhooks import Receiver, _project, _wait_delivery
from visiofirm import events
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import _now, project, webhook, webhook_delivery
from visiofirm.errors import Conflict, DatabaseBusy
from visiofirm.services import webhooks

pytestmark = pytest.mark.slow
install, receiver = test_webhooks.install, test_webhooks.receiver


def _hook(client, folder: str, url: str) -> dict:
    made = client.post("/webhooks", json={"url": url, "events": ["annotations.saved"], "project": folder})
    assert made.status_code == 201, made.text
    return made.json()


def _save(client, folder: str) -> None:
    body = {"annotations": [{"label": "car", "bbox": [2, 2, 10, 10]}]}
    assert client.put(f"/projects/{folder}/images/im0.png/annotations", json=body).status_code == 200


def _event(folder: str) -> events.Event:
    with connection() as conn:
        found = conn.execute(select(project.c.id, project.c.org_id).where(project.c.folder == folder)).one()
    return events.Event(action="annotations.saved", project_id=found.id, org_id=found.org_id, target="1")


def _being_sent() -> list[webhooks._Receiver]:
    """The webhooks with an attempt under way, copied under the lock: the sending threads change them."""
    with webhooks._dispatcher._lock:
        return list(webhooks._dispatcher._sending)


def _until(found, *, timeout: float = 8.0):
    """The first true answer of ``found``, asked again and again."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        answer = found()
        if answer:
            return answer
        time.sleep(0.02)
    raise AssertionError("it never came")


def _refusing_url() -> str:
    """An address of this machine where nobody listens."""
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{taken.getsockname()[1]}/hook"


def _delivery(client, webhook_id: int) -> dict:
    return client.get(f"/webhooks/{webhook_id}/deliveries").json()[0]


def test_receivers_that_hang_or_refuse_hold_up_nobody(install, receiver, monkeypatch):
    """Deliveries slept between attempts in the job pool: one dead receiver stopped everyone's exports."""
    monkeypatch.delenv("VISIOFIRM_WEBHOOK_BACKOFF", raising=False)
    client = install["client"]
    folder = _project(client)
    receiver.answering.clear()
    dead = _refusing_url()
    for url in (receiver.url, receiver.url, receiver.url, dead, dead, dead):
        _hook(client, folder, url)
    for _ in range(3):
        _save(client, folder)
    body = {"action": "export", "format": "COCO", "images": ["im0.png"]}
    started = client.post(f"/projects/{folder}/images/bulk", json=body)
    assert started.status_code in (200, 202), started.text
    job = client.get(f"/jobs/{started.json()['id']}", params={"wait": 5}).json()
    assert job["state"] == "completed", job

    # Nor do they keep another receiver waiting for its own.
    other = Receiver()
    try:
        hook = _hook(client, folder, other.url)
        _save(client, folder)
        _until(lambda: other.requests, timeout=5)
        assert _wait_delivery(client, hook["id"], _delivery(client, hook["id"])["id"])["status"] == "success"
    finally:
        other.close()


def test_a_failed_attempt_is_put_off_by_the_backoff(install, receiver, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0.1,0.6")
    client = install["client"]
    folder = _project(client)
    receiver.statuses = [503, 503, 200]
    hook = _hook(client, folder, receiver.url)
    started = time.monotonic()
    _save(client, folder)
    waiting = _until(lambda: (row := _delivery(client, hook["id"]))["attempts"] == 2 and row["error"] and row)
    assert (waiting["status"], waiting["error"]) == ("pending", "HTTP 503")
    assert waiting["next_attempt_at"] is not None
    done = _wait_delivery(client, hook["id"], waiting["id"])
    assert (done["status"], done["attempts"], done["next_attempt_at"]) == ("success", 3, None)
    assert time.monotonic() - started >= 0.7


def test_two_processes_make_each_attempt_once(install, receiver, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    client = install["client"]
    folder = _project(client)
    _hook(client, folder, receiver.url)
    event = _event(folder)
    webhooks.stop()
    second = None
    try:
        (contested,) = webhooks.handle_event(event)
        with ThreadPoolExecutor(8) as pool:
            claims = list(pool.map(webhooks._claim, [contested] * 8))
        assert [claim.number for claim in claims if claim is not None] == [1]

        ids = [webhooks.handle_event(event)[0] for _ in range(20)]
        webhooks.start()
        second = webhooks._Dispatcher()  # as another process has
        _until(lambda: all(webhooks.get_delivery(i).status == "success" for i in ids))
        assert all(webhooks.get_delivery(i).attempts == 1 for i in ids)
        sent = [request["headers"]["x-visiofirm-delivery"] for request in receiver.requests]
        assert len(sent) == len(set(sent)) == 20
    finally:
        if second is not None:
            second.stop()
        webhooks.start()


def test_a_restart_goes_on_with_what_was_pending(install, receiver):
    client = install["client"]
    folder = _project(client)
    _hook(client, folder, receiver.url)
    event = _event(folder)
    webhooks.stop()
    try:
        (untried,), (cut_short,), (under_way,) = (webhooks.handle_event(event) for _ in range(3))
        assert webhooks._claim(cut_short) and webhooks._claim(under_way)
        with transaction() as conn:  # the process that made this attempt died a while ago
            conn.execute(
                webhook_delivery.update()
                .where(webhook_delivery.c.id == cut_short)
                .values(next_attempt_at=_now() - timedelta(seconds=1))
            )
        time.sleep(0.2)
        assert receiver.requests == []
    finally:
        webhooks.start()
    for delivery_id, attempts in ((untried, 1), (cut_short, 2)):
        _until(lambda i=delivery_id: webhooks.get_delivery(i).status == "success")
        assert webhooks.get_delivery(delivery_id).attempts == attempts
    # Another process may still be making this one.
    assert webhooks.get_delivery(under_way).status == "pending" and len(receiver.requests) == 2


def test_disabling_or_deleting_a_webhook_ends_its_attempts(install, receiver, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "2")
    client = install["client"]
    folder = _project(client)
    receiver.default_status = 500
    hook = _hook(client, folder, receiver.url)

    def tried_once() -> dict:
        _save(client, folder)
        return _until(lambda: (row := _delivery(client, hook["id"]))["response_status"] and row)

    first = tried_once()
    assert client.patch(f"/webhooks/{hook['id']}", json={"enabled": False}).status_code == 200
    ended = _wait_delivery(client, hook["id"], first["id"])
    assert (ended["status"], ended["attempts"]) == ("failed", 1) and "disabled" in ended["error"]

    client.patch(f"/webhooks/{hook['id']}", json={"enabled": True})
    tried_once()
    assert client.delete(f"/webhooks/{hook['id']}").status_code == 204
    time.sleep(2.2)
    assert len(receiver.requests) == 2


def test_an_attempt_ends_however_slowly_the_answer_comes(monkeypatch):
    monkeypatch.setattr(webhooks, "ATTEMPT_TIMEOUT", 0.5)
    over = threading.Event()

    def drip(head: bytes) -> str:
        server = socket.create_server(("127.0.0.1", 0))

        def serve() -> None:
            with server, server.accept()[0] as line:
                try:
                    line.sendall(head)
                    while not over.wait(0.05):
                        line.sendall(b"x")
                except OSError:
                    return

        threading.Thread(target=serve, daemon=True).start()
        return f"http://127.0.0.1:{server.getsockname()[1]}/hook"

    try:
        started = time.monotonic()
        with pytest.raises(httpx.ReadTimeout):
            webhooks._post(drip(b"HTTP/1.1 200 OK\r\nX-Slow: "), content=b"{}", headers={})
        # The status has come: the receiver took it, whatever it goes on to say.
        found = webhooks._post(drip(b"HTTP/1.1 202 Accepted\r\n\r\n"), content=b"{}", headers={})
        assert found.status_code == 202 and set(found.text) == {"x"}
        assert time.monotonic() - started < 3
    finally:
        over.set()


def _away() -> OperationalError:
    return OperationalError("UPDATE", {}, Exception("database is locked"))


def test_an_answer_for_a_deleted_webhook_is_not_taken_for_the_next_ones(install, receiver, monkeypatch):
    """SQLite gives the ids of a deleted webhook and its delivery to the next ones."""
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "60")
    client = install["client"]
    folder = _project(client)
    receiver.answering.clear()
    old = _hook(client, folder, receiver.url)
    _save(client, folder)
    _until(lambda: receiver.requests)
    client.delete(f"/webhooks/{old['id']}")

    other = Receiver()
    other.default_status = 503
    other.answering.clear()
    try:
        new = _hook(client, folder, other.url)
        _save(client, folder)
        _until(lambda: other.requests)
        receiver.answering.set()  # the old answer comes while the new attempt, also the first, is under way
        _until(lambda: not [r for r in _being_sent() if r[1] != _made(new["id"])])
        waiting = _delivery(client, new["id"])
        assert (waiting["status"], waiting["response_status"]) == ("pending", None)
        assert client.get(f"/webhooks/{new['id']}").json()["last_status"] is None
        other.answering.set()
        tried = _until(lambda: (row := _delivery(client, new["id"]))["error"] and row)
        assert (tried["status"], tried["error"]) == ("pending", "HTTP 503")
        assert tried["next_attempt_at"] is not None
    finally:
        other.close()


def _made(webhook_id: int):
    with connection() as conn:
        return conn.execute(select(webhook.c.created_at).where(webhook.c.id == webhook_id)).scalar_one()


@pytest.mark.parametrize(
    "failure",
    [_away, lambda: Conflict("Someone else was changing the same data"), lambda: DatabaseBusy("Busy")],
)
def test_an_event_is_not_sent_again_because_the_database_was_locked(install, receiver, monkeypatch, failure):
    client = install["client"]
    folder = _project(client)
    hook = _hook(client, folder, receiver.url)
    locked = 3
    real = webhooks.transaction

    def transaction_():
        nonlocal locked
        if receiver.requests and locked and threading.current_thread().name.startswith("visiofirm-webhook_"):
            locked -= 1
            raise failure()
        return real()

    monkeypatch.setattr(webhooks, "transaction", transaction_)
    _save(client, folder)
    done = _wait_delivery(client, hook["id"], _delivery(client, hook["id"])["id"])
    assert (done["status"], done["attempts"], len(receiver.requests), locked) == ("success", 1, 1, 0)


def test_a_lock_while_claiming_pauses_sending_for_a_moment_only(install, receiver, monkeypatch):
    client = install["client"]
    folder = _project(client)
    _hook(client, folder, receiver.url)
    failures = [_away()]
    real = webhooks._claim

    def claim(delivery_id: int):
        if failures:
            raise failures.pop()
        return real(delivery_id)

    monkeypatch.setattr(webhooks, "_claim", claim)
    _save(client, folder)
    _until(lambda: receiver.requests, timeout=5)
    assert failures == []


def test_webhooks_take_turns_however_much_each_has_queued(install, receiver, monkeypatch):
    """Four receivers that hang held every thread, attempt after attempt, for minutes."""
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    monkeypatch.setattr(webhooks, "ATTEMPT_TIMEOUT", 0.5)
    monkeypatch.setattr(webhooks, "SENDERS", 2)
    client = install["client"]
    folder, elsewhere = _project(client), _project(client)
    receiver.answering.clear()
    for _ in range(4):
        _hook(client, folder, receiver.url)
    webhooks.stop()  # a dispatcher with two threads
    webhooks.start()
    other = Receiver()
    try:
        for _ in range(5):  # 20 events, 80 attempts of half a second, two at a time
            _save(client, folder)
        _until(lambda: len(receiver.requests) >= 2)
        _hook(client, elsewhere, other.url)
        started = time.monotonic()
        _save(client, elsewhere)
        _until(lambda: other.requests, timeout=10)
        assert time.monotonic() - started < 2.5
    finally:
        other.close()
        monkeypatch.undo()
        webhooks.stop()
        webhooks.start()


def test_what_has_been_due_longest_goes_first(install, receiver):
    client = install["client"]
    folder = _project(client)
    first, second = (_hook(client, folder, receiver.url)["id"] for _ in range(2))
    webhooks.stop()
    try:
        ids = {}
        for _ in range(2):
            webhooks.handle_event(_event(folder))
        now = _now()
        for hook, dues in ((first, (30, 60)), (second, (90, 10))):
            ids[hook] = sorted(row["id"] for row in client.get(f"/webhooks/{hook}/deliveries").json())
            for delivery_id, ago in zip(ids[hook], dues, strict=True):
                with transaction() as conn:
                    conn.execute(
                        webhook_delivery.update()
                        .where(webhook_delivery.c.id == delivery_id)
                        .values(next_attempt_at=now - timedelta(seconds=ago))
                    )
        idle = webhooks._Dispatcher.__new__(webhooks._Dispatcher)
        idle._lock, idle._sending, idle._turns = threading.Lock(), Counter(), {}
        mine = {*ids[first], *ids[second]}
        assert [d for d, _ in idle._next(now) if d in mine] == [ids[second][0], ids[first][1]]
    finally:
        webhooks.start()
