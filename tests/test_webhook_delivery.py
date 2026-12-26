"""How webhook deliveries are sent: on threads of their own, put off rather than slept
through, once per attempt whatever the number of processes, and after a restart."""

from __future__ import annotations

import gzip
import itertools
import socket
import threading
import uuid
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from tests import webhooking
from tests.webhooking import (
    Receiver,
    event_of,
    last_delivery,
    new_hook,
    new_project,
    save,
    until,
    wait_delivery,
)
from visiofirm.db import webhook_deliveries
from visiofirm.db.engine import atomic, connection, transaction
from visiofirm.db.tables import _now, webhook, webhook_delivery
from visiofirm.errors import Conflict, DatabaseBusy, NotFound
from visiofirm.observability.incidents.reading import list_incidents
from visiofirm.services.webhooks import attempting, dispatching, queueing, running, sending

pytestmark = pytest.mark.slow
install, receiver = webhooking.install, webhooking.receiver


def _being_sent() -> list[webhook_deliveries.Receiver]:
    """The webhooks with an attempt under way, copied under the lock: the sending threads change them."""
    with dispatching._dispatcher._lock:
        return list(dispatching._dispatcher._sending)


def _time_passes(delivery_id: int) -> None:
    """Until what is pending is due; it is sent by whoever sends."""
    with transaction() as conn:
        row = webhook_delivery.update().where(webhook_delivery.c.id == delivery_id)
        conn.execute(row.values(next_attempt_at=_now() - timedelta(seconds=1)))
    dispatching.wake()


def _refusing_url() -> str:
    """An address of this machine where nobody listens."""
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{taken.getsockname()[1]}/hook"


def test_receivers_that_hang_or_refuse_hold_up_nobody(install, receiver, monkeypatch):
    """Deliveries slept between attempts in the job pool: one dead receiver stopped everyone's exports."""
    monkeypatch.delenv("VISIOFIRM_WEBHOOK_BACKOFF", raising=False)
    client = install["client"]
    folder = new_project(client)
    receiver.answering.clear()
    dead = _refusing_url()
    for url in (receiver.url, receiver.url, receiver.url, dead, dead, dead):
        new_hook(client, folder, url)
    for _ in range(3):
        save(client, folder)
    body = {"action": "export", "format": "COCO", "images": ["im0.png"]}
    started = client.post(f"/projects/{folder}/images/bulk", json=body)
    assert started.status_code in (200, 202), started.text
    job = client.get(f"/jobs/{started.json()['id']}", params={"wait": 5}).json()
    assert job["state"] == "completed", job

    # Nor do they keep another receiver waiting for its own.
    other = Receiver()
    try:
        hook = new_hook(client, folder, other.url)
        save(client, folder)
        until(lambda: other.requests, timeout=5)
        assert (
            wait_delivery(client, hook["id"], last_delivery(client, hook["id"])["id"])["status"] == "success"
        )
    finally:
        other.close()


def test_a_failed_attempt_is_put_off_by_the_backoff(install, receiver, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,3600")
    client = install["client"]
    folder = new_project(client)
    receiver.statuses = [503, 503, 200]
    hook = new_hook(client, folder, receiver.url)
    save(client, folder)

    def refused_twice() -> dict:
        row = last_delivery(client, hook["id"])
        # While the second is being made, the row has the error of the first and the time of the claim.
        until_next = datetime.fromisoformat(row["next_attempt_at"] or row["created_at"]) - datetime.now(UTC)
        return row if row["attempts"] == 2 and until_next > attempting.LEASE else {}

    waiting = until(refused_twice)
    assert (waiting["status"], waiting["error"]) == ("pending", "HTTP 503")
    put_off = datetime.fromisoformat(waiting["next_attempt_at"]) - datetime.now(UTC)
    # A virtual machine's clock may be set back a little meanwhile.
    assert timedelta(minutes=50) < put_off <= timedelta(hours=1, seconds=1)
    _time_passes(waiting["id"])
    done = wait_delivery(client, hook["id"], waiting["id"])
    assert (done["status"], done["attempts"], done["next_attempt_at"]) == ("success", 3, None)


def test_two_processes_make_each_attempt_once(install, receiver, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    client = install["client"]
    folder = new_project(client)
    new_hook(client, folder, receiver.url)
    event = event_of(folder)
    running.stop()
    second = None
    try:
        (contested,) = queueing.on_event(event)
        with ThreadPoolExecutor(8) as pool:
            claims = list(pool.map(attempting.claim, [contested] * 8))
        assert [claim.number for claim in claims if claim is not None] == [1]

        ids = [queueing.on_event(event)[0] for _ in range(20)]
        running.start()
        second = dispatching.Dispatcher()  # as another process has
        until(lambda: all(webhook_deliveries.get(i).status == "success" for i in ids))
        assert all(webhook_deliveries.get(i).attempts == 1 for i in ids)
        sent = [request["headers"]["x-visiofirm-delivery"] for request in receiver.requests]
        assert len(sent) == len(set(sent)) == 20
    finally:
        if second is not None:
            second.stop()
        running.start()


def test_a_restart_goes_on_with_what_was_pending(install, receiver):
    client = install["client"]
    folder = new_project(client)
    new_hook(client, folder, receiver.url)
    event = event_of(folder)
    running.stop()
    try:
        (untried,), (cut_short,), (under_way,) = (queueing.on_event(event) for _ in range(3))
        assert attempting.claim(cut_short) and attempting.claim(under_way)
        _time_passes(cut_short)  # the process that made this attempt died a while ago
        assert receiver.requests == []
    finally:
        running.start()
    for delivery_id, attempts in ((untried, 1), (cut_short, 2)):
        until(lambda i=delivery_id: webhook_deliveries.get(i).status == "success")
        assert webhook_deliveries.get(delivery_id).attempts == attempts
    # Another process may still be making this one.
    assert webhook_deliveries.get(under_way).status == "pending" and len(receiver.requests) == 2


def test_disabling_or_deleting_a_webhook_ends_its_attempts(install, receiver, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "3600")
    client = install["client"]
    folder = new_project(client)
    receiver.default_status = 500
    hook = new_hook(client, folder, receiver.url)

    def tried_once() -> dict:
        save(client, folder)
        return until(lambda: (row := last_delivery(client, hook["id"]))["response_status"] and row)

    first = tried_once()
    assert client.patch(f"/webhooks/{hook['id']}", json={"enabled": False}).status_code == 200
    _time_passes(first["id"])
    ended = wait_delivery(client, hook["id"], first["id"])
    assert (ended["status"], ended["attempts"]) == ("failed", 1) and "disabled" in ended["error"]

    client.patch(f"/webhooks/{hook['id']}", json={"enabled": True})
    second = tried_once()
    assert client.delete(f"/webhooks/{hook['id']}").status_code == 204
    with pytest.raises(NotFound):
        webhook_deliveries.get(second["id"])
    assert len(receiver.requests) == 2


def test_an_attempt_ends_however_slowly_the_answer_comes(monkeypatch):
    """These answers never come to an end: that the calls do is what is tested."""
    monkeypatch.setattr(sending, "ATTEMPT_TIMEOUT", 3)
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
        with pytest.raises(httpx.ReadTimeout):
            sending.post(drip(b"HTTP/1.1 200 OK\r\nX-Slow: "), content=b"{}", headers={})
        # The status has come: the receiver took it, whatever it goes on to say.
        found = sending.post(drip(b"HTTP/1.1 202 Accepted\r\n\r\n"), content=b"{}", headers={})
        assert found.status_code == 202 and set(found.text) == {"x"}
    finally:
        over.set()


def _away() -> OperationalError:
    return OperationalError("UPDATE", {}, Exception("database is locked"))


def test_an_answer_for_a_deleted_webhook_is_not_taken_for_the_next_ones(install, receiver, monkeypatch):
    """SQLite gives the ids of a deleted webhook and its delivery to the next ones."""
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "60")
    client = install["client"]
    folder = new_project(client)
    receiver.answering.clear()
    old = new_hook(client, folder, receiver.url)
    save(client, folder)
    until(lambda: receiver.requests)
    client.delete(f"/webhooks/{old['id']}")

    other = Receiver()
    other.default_status = 503
    other.answering.clear()
    try:
        new = new_hook(client, folder, other.url)
        save(client, folder)
        until(lambda: other.requests)
        receiver.answering.set()  # the old answer comes while the new attempt, also the first, is under way
        until(lambda: not [r for r in _being_sent() if r[1] != _made(new["id"])])
        waiting = last_delivery(client, new["id"])
        assert (waiting["status"], waiting["response_status"]) == ("pending", None)
        assert client.get(f"/webhooks/{new['id']}").json()["last_status"] is None
        other.answering.set()
        tried = until(lambda: (row := last_delivery(client, new["id"]))["error"] and row)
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
    folder = new_project(client)
    hook = new_hook(client, folder, receiver.url)
    locked = 3
    real = webhook_deliveries.transaction

    def transaction_():
        nonlocal locked
        if receiver.requests and locked and threading.current_thread().name.startswith("visiofirm-webhook_"):
            locked -= 1
            raise failure()
        return real()

    monkeypatch.setattr(webhook_deliveries, "transaction", transaction_)
    save(client, folder)
    done = wait_delivery(client, hook["id"], last_delivery(client, hook["id"])["id"])
    assert (done["status"], done["attempts"], len(receiver.requests), locked) == ("success", 1, 1, 0)


def test_a_fault_of_ours_while_sending_is_an_incident_and_not_the_receivers(install, receiver, monkeypatch):
    client = install["client"]
    folder = new_project(client)
    hook = new_hook(client, folder, receiver.url)
    said = f"a slip {uuid.uuid4().hex[:8]}"

    def slip(*_args, **_kwargs):
        raise TypeError(said)

    monkeypatch.setattr(attempting, "post", slip)
    save(client, folder)
    [found] = until(lambda: list_incidents(search=said))
    assert (found.source, found.culprit, found.title) == ("server", "webhook deliveries", "TypeError")
    waiting = last_delivery(client, hook["id"])
    assert (waiting["status"], waiting["error"], waiting["response_status"]) == ("pending", None, None)
    assert waiting["next_attempt_at"] is not None  # when the claim runs out


def test_a_lock_while_claiming_pauses_sending_for_a_moment_only(install, receiver, monkeypatch):
    client = install["client"]
    folder = new_project(client)
    new_hook(client, folder, receiver.url)
    before = datetime.now(UTC)
    failures = [_away()]
    real = attempting.claim

    def claim(delivery_id: int):
        if failures:
            raise failures.pop()
        return real(delivery_id)

    monkeypatch.setattr(dispatching, "claim", claim)
    save(client, folder)
    until(lambda: receiver.requests)
    assert failures == []
    assert not list_incidents(search="webhook deliveries", since=before)


def test_webhooks_take_turns_however_much_each_has_queued(install, receiver, monkeypatch):
    """Four receivers that hang held every thread, attempt after attempt, for minutes."""
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    monkeypatch.setattr(dispatching, "SENDERS", 2)
    client = install["client"]
    folder, elsewhere = new_project(client), new_project(client)
    receiver.answering.clear()
    for _ in range(4):
        new_hook(client, folder, receiver.url)
    running.stop()  # a dispatcher with two threads
    running.start()
    other = Receiver()
    try:
        for _ in range(5):  # 20 deliveries, two at a time
            save(client, folder)
        until(lambda: len(receiver.requests) == 2)
        new_hook(client, elsewhere, other.url)
        save(client, elsewhere)
        receiver.answering.set()
        until(lambda: other.requests and len(receiver.requests) == 20, timeout=30)
        before = [one for one in receiver.requests if one["at"] < other.requests[0]["at"]]
        assert len(before) < 10
    finally:
        other.close()
        monkeypatch.undo()
        running.stop()
        running.start()


def test_what_has_been_due_longest_goes_first(install, receiver):
    client = install["client"]
    folder = new_project(client)
    first, second = (new_hook(client, folder, receiver.url)["id"] for _ in range(2))
    running.stop()
    try:
        ids = {}
        for _ in range(2):
            queueing.on_event(event_of(folder))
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
        idle = dispatching.Dispatcher.__new__(dispatching.Dispatcher)
        idle._lock, idle._sending, idle._turns = threading.Lock(), Counter(), {}
        mine = {*ids[first], *ids[second]}
        assert [d for d, _ in idle._next(now) if d in mine] == [ids[second][0], ids[first][1]]
    finally:
        running.start()


def test_a_plugin_queues_a_delivery_of_its_own(install, receiver):
    """It is sent as the core's own are, and only once the change it tells of is saved."""
    client = install["client"]
    folder = new_project(client)
    hook = new_hook(client, folder, receiver.url)
    payload = queueing.event_payload(event_of(folder)) | {"event": "merge_request.opened"}
    made = queueing.queue_delivery(hook["id"], "merge_request.opened", payload)
    done = wait_delivery(client, hook["id"], made)
    assert (done["status"], done["event"]) == ("success", "merge_request.opened")
    assert len(receiver.requests) == 1


def test_a_delivery_is_not_sent_before_the_change_it_tells_of_is_saved(install, receiver, monkeypatch):
    folder = new_project(install["client"])
    hook = new_hook(install["client"], folder, receiver.url)
    payload = queueing.event_payload(event_of(folder))
    woken: list[bool] = []
    monkeypatch.setattr(dispatching, "wake", lambda: woken.append(True))
    with atomic():
        queueing.queue_delivery(hook["id"], "annotations.saved", payload)
        assert woken == []
    assert woken == [True]


def test_a_slow_receiver_holds_two_threads_and_no_more(install, receiver):
    client = install["client"]
    folder, elsewhere = new_project(client), new_project(client)
    receiver.answering.clear()
    new_hook(client, folder, receiver.url)
    other = Receiver()
    try:
        for _ in range(6):
            save(client, folder)
        until(lambda: len(receiver.requests) == 2)
        new_hook(client, elsewhere, other.url)
        save(client, elsewhere)
        until(lambda: other.requests)  # so what was due has been looked at again
        assert len(receiver.requests) == dispatching.PER_WEBHOOK == 2
        receiver.answering.set()
        until(lambda: len(receiver.requests) == 6)
    finally:
        other.close()


def _answers_with(head: bytes, blocks: Iterator[bytes], asked: list[bytes]) -> str:
    """The address of a receiver that answers once, with these."""
    server = socket.create_server(("127.0.0.1", 0))

    def serve() -> None:
        with server, server.accept()[0] as line:
            asked.append(line.recv(65536))
            try:
                line.sendall(head)
                for block in blocks:
                    line.sendall(block)
            except OSError:  # it has heard enough
                return

    threading.Thread(target=serve, daemon=True).start()
    return f"http://127.0.0.1:{server.getsockname()[1]}/hook"


def test_an_answer_is_read_up_to_a_limit() -> None:
    url = _answers_with(b"HTTP/1.1 200 OK\r\n\r\n", itertools.repeat(b"x" * 65536), [])
    found = sending.post(url, content=b"{}", headers={})
    assert 64 * 1024 <= len(found.content) <= 256 * 1024


def test_an_answer_that_is_packed_is_not_unpacked() -> None:
    """A few hundred bytes may stand for as many megabytes."""
    packed = gzip.compress(b"x" * 32_000_000)
    head = f"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: {len(packed)}\r\n\r\n"
    asked: list[bytes] = []
    found = sending.post(_answers_with(head.encode(), iter([packed]), asked), content=b"{}", headers={})
    assert found.status_code == 200 and found.content == b""
    assert b"accept-encoding: identity" in asked[0].lower()
