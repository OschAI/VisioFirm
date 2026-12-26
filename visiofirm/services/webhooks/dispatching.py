"""The threads that send the deliveries that are due."""

from __future__ import annotations

import logging
import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime

from visiofirm.db import webhook_deliveries
from visiofirm.db.engine import NOT_NOW
from visiofirm.db.tables import _now
from visiofirm.db.webhook_deliveries import Attempt, Receiver
from visiofirm.observability.incidents.places import Where
from visiofirm.observability.incidents.recording import record_exception
from visiofirm.services.webhooks.attempting import MAX_ATTEMPTS, claim, make

logger = logging.getLogger(__name__)

SENDERS = 16  # attempts at once
PER_WEBHOOK = 2  # of them for one webhook: a second only while half the senders are free
LOOK_AGAIN_SECONDS = 30.0  # for rows another process left behind


class Dispatcher:
    """Sends the deliveries that are due, each attempt on one of a few threads of its own.

    Webhooks take turns, the one that has waited longest first, whatever each has
    queued; one whose receiver hangs holds a thread for an attempt, then goes to
    the back.
    """

    def __init__(self, meanwhile: Callable[[], None] = lambda: None) -> None:
        self._meanwhile = meanwhile
        self._wakeup = threading.Event()
        self._stopping = False
        self._lock = threading.Lock()
        self._sending: Counter[Receiver] = Counter()  # attempts being made
        self._turns: dict[Receiver, int] = {}  # when each last had one, counted in attempts
        self._turn = 0
        self._running: set[Future[None]] = set()
        self._pool = ThreadPoolExecutor(max_workers=SENDERS, thread_name_prefix="visiofirm-webhook")
        self._thread = threading.Thread(target=self._run, name="visiofirm-webhooks", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        """Look for due deliveries now."""
        self._wakeup.set()

    def stop(self) -> None:
        """Start no more attempts, and give those being made a moment to be recorded."""
        self._stopping = True
        self.wake()
        self._thread.join()
        self._pool.shutdown(wait=False)
        wait(set(self._running), timeout=3)

    def _run(self) -> None:
        failures = 0
        while not self._stopping:
            self._wakeup.clear()
            try:
                pause = self._send_due()
                self._meanwhile()
                failures = 0
            except Exception as exc:  # whatever it is, the next look may do better
                logger.exception("Could not look for webhook deliveries to send, or for what else is due")
                _file(exc)
                pause = min(2.0**failures, LOOK_AGAIN_SECONDS)
                failures += 1
            self._wakeup.wait(pause)

    def _send_due(self) -> float:
        """Start every attempt that is due and has a thread; the seconds until there may be another."""
        while not self._stopping:
            now = _now()
            started = [self._start(delivery_id, receiver) for delivery_id, receiver in self._next(now)]
            if any(started):
                continue
            soonest = webhook_deliveries.next_due(now)
            if soonest is None:
                return LOOK_AGAIN_SECONDS  # an event, or the end of an attempt, wakes it sooner
            return min(max((soonest - now).total_seconds(), 0.0), LOOK_AGAIN_SECONDS)
        return 0.0

    def _next(self, now: datetime) -> list[tuple[int, Receiver]]:
        """The delivery each webhook has waited longest with, if one is due; whose turn it is first."""
        found = webhook_deliveries.due(now)
        with self._lock:
            waiting = {receiver for _, receiver in found}
            self._turns = {r: turn for r, turn in self._turns.items() if r in waiting or r in self._sending}
            return sorted(found, key=lambda each: (self._sending[each[1]], self._turns.get(each[1], 0)))

    def _start(self, delivery_id: int, receiver: Receiver) -> bool:
        """Begin the delivery's next attempt if there is room for one; whether to look for more."""
        with self._lock:
            busy, total = self._sending[receiver], self._sending.total()
        if total >= SENDERS or busy >= PER_WEBHOOK or (busy and total >= SENDERS // 2):
            return False
        attempt = claim(delivery_id)
        if attempt is None:
            return True  # another process has it, and this webhook may have more
        with self._lock:
            self._sending[receiver] += 1
            self._turn += 1
            self._turns[receiver] = self._turn
        sending = self._pool.submit(make, attempt, limit=MAX_ATTEMPTS)
        self._running.add(sending)
        sending.add_done_callback(lambda done: self._ended(done, attempt, receiver))
        return True

    def _ended(self, sending: Future[None], attempt: Attempt, receiver: Receiver) -> None:
        self._running.discard(sending)
        failure = sending.exception()
        if failure is not None:  # not the receiver's doing: tried again when the claim runs out
            logger.error("Webhook delivery %s broke off", attempt.delivery_id, exc_info=failure)
            _file(failure)
        with self._lock:
            self._sending[receiver] -= 1
            self._sending += Counter()  # forgets the webhooks with none
        self.wake()


def _file(failure: BaseException) -> None:
    """As an incident, unless it is only that the database is busy or away."""
    if not isinstance(failure, NOT_NOW):
        record_exception("server", failure, culprit="webhook deliveries", where=Where())


_dispatcher: Dispatcher | None = None


def begin(meanwhile: Callable[[], None]) -> None:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = Dispatcher(meanwhile)


def end() -> None:
    global _dispatcher
    if _dispatcher is not None:
        _dispatcher.stop()
        _dispatcher = None


def wake() -> None:
    """Have what was queued sent now, if this process sends."""
    if _dispatcher is not None:
        _dispatcher.wake()
