"""The conversation with the server, written once for both clients.

A request with its retries, a streamed download and an upload are each a
generator of *steps*: send this, pause, read that file. The generator holds
all the decisions and none of the waiting. :class:`~visiofirm.sdk.Client`
performs the steps by blocking; :class:`~visiofirm.sdk.AsyncClient` awaits
them, with the disk work on a thread so the event loop keeps running.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Generator, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import IO, Self, TypedDict, TypeVar, Unpack, cast

import httpx
from pydantic import JsonValue

from visiofirm import __version__
from visiofirm.errors import AuthenticationFailed, VisioFirmError
from visiofirm.schemas import BatchStored, RejectedFile, UploadCreated, UploadStatus
from visiofirm.sdk import _http, _shared
from visiofirm.sdk._shared import (
    Progress,
    UploadPlan,
    close_all,
    file_id,
    opened,
    plan_upload,
    progress_of,
    size_of,
)
from visiofirm.sdk.config import from_environment
from visiofirm.sdk.models import Staged, one

T = TypeVar("T")
SIGN_IN, SECOND_STEP = "/auth/login", "/auth/2fa"  # the sign-in pages, outside /api/v1
SESSION_COOKIE, PENDING_COOKIE = "access_token", "vf_2fa"
# What a download reads from the network, and writes to disk, at a time.
BLOCK_BYTES = 1024 * 1024

PathParams = Mapping[str, str | int]


class Sent(TypedDict, total=False):
    """What a request carries besides its method and URL."""

    params: _http.Query | None
    json: JsonValue
    data: _http.Form | None
    files: _http.Files | None
    headers: Mapping[str, str] | None
    timeout: float | None
    # Whether a write may be sent again after a lost answer; reads always are.
    resend: bool | None


# ------------------------------------------------------------------------ steps
@dataclass(frozen=True, slots=True)
class Send:
    """Send the request; answered with the response. ``stream`` leaves its body to be saved."""

    request: httpx.Request
    stream: bool = False
    # The body is read from open files as it goes out.
    has_files: bool = False


@dataclass(frozen=True, slots=True)
class Drain:
    """Read what is left of a refused response, so its error can be read, and close it."""

    response: httpx.Response


@dataclass(frozen=True, slots=True)
class Save:
    """Write a streamed response's body to ``sink``, calling ``advance`` with each block's size."""

    response: httpx.Response
    sink: IO[bytes]
    advance: Callable[[int], None]


@dataclass(frozen=True, slots=True)
class Close:
    response: httpx.Response


@dataclass(frozen=True, slots=True)
class Pause:
    seconds: float


@dataclass(frozen=True, slots=True)
class Disk:
    """Run ``action``, which touches files; answered with what it returns."""

    action: Callable[[], object]


Step = Send | Drain | Save | Close | Pause | Disk
Steps = Generator[Step, object, T]


def on_disk(action: Callable[[], T]) -> Steps[T]:
    return cast(T, (yield Disk(action)))


# ------------------------------------------------------------------- transport
class Transport:
    """What a client knows about its server, and the steps of each kind of request."""

    _http: httpx.Client | httpx.AsyncClient

    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        *,
        api_key: str | None = None,
        timeout: float = 60.0,
        retries: int = 3,
        backoff: float = 0.5,
        user_agent: str = f"visiofirm-sdk/{__version__}",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retry = _http.Retry(retries, backoff)
        self._headers = {"User-Agent": user_agent}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"
        self._http = self._connection()

    def _connection(self) -> httpx.Client | httpx.AsyncClient:
        raise NotImplementedError

    @classmethod
    def from_env(cls, *, timeout: float = 60.0, retries: int = 3) -> Self:
        """``VISIOFIRM_URL`` and ``VISIOFIRM_API_KEY``, else the server and token ``visiofirm login`` stored."""
        url, token = from_environment()
        return cls(url, api_key=token, timeout=timeout, retries=retries)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.base_url!r})"

    def _exchange(
        self, method: str, url: str, *, stream: bool = False, **sent: Unpack[Sent]
    ) -> Steps[httpx.Response]:
        """One request, retried while that is safe; a refusal raises its typed error."""
        timeout, resend, files = sent.get("timeout"), sent.get("resend"), sent.get("files")
        request = self._http.build_request(
            method,
            url,
            params=_http.query(sent.get("params")),
            json=sent.get("json"),
            data=sent.get("data"),
            files=files,
            headers=sent.get("headers"),
            timeout=self.timeout if timeout is None else timeout,
        )
        resend = method in _http.READS if resend is None else resend
        attempt = 0
        while True:
            try:
                response = cast(httpx.Response, (yield Send(request, stream=stream, has_files=bool(files))))
            except httpx.TransportError as exc:
                pause = self.retry.wait(attempt, resend=resend, answer=exc)
                if pause is None:
                    raise _http.unreachable(self.base_url, exc) from exc
            else:
                pause = self.retry.wait(attempt, resend=resend, answer=response)
                if pause is None and not response.is_error:
                    return response
                yield Drain(response)
                if pause is None:
                    raise _http.error(response)
            yield Pause(pause)
            attempt += 1

    def _answer(self, method: str, url: str, **sent: Unpack[Sent]) -> Steps[JsonValue | bytes]:
        return _http.decode((yield from self._exchange(method, url, **sent)))

    def _routed(
        self, method: str, route: str, path: PathParams | None = None, **sent: Unpack[Sent]
    ) -> Steps[JsonValue | bytes]:
        """``route`` is the API's own template (``/projects/{name}``), filled from ``path``."""
        return self._answer(method, _http.url(route, path or {}), **sent)

    def _signed_in(self, username: str, password: str, code: str | None) -> Steps[None]:
        """Sign in as the login page does; the session cookie stays with this client."""
        form: _http.Form = {"identifier": username, "password": password}
        yield from self._exchange("POST", SIGN_IN, data=form)
        if PENDING_COOKIE in self._http.cookies:
            if code is None:
                raise AuthenticationFailed(
                    "This account uses two-step sign-in: pass its code (or a recovery code)",
                    reason="two_factor",
                )
            yield from self._exchange("POST", SECOND_STEP, data={"code": code})
        if SESSION_COOKIE not in self._http.cookies:
            raise AuthenticationFailed("Sign-in failed: wrong username, email, password or code")

    def _saved(
        self,
        method: str,
        route: str,
        path: PathParams,
        *,
        to: str | Path,
        json: JsonValue,
        progress: Progress,
    ) -> Steps[Path]:
        """Stream a file to ``to``, written beside it first.

        However it ends -- a dropped connection, a cancelled task, a timeout,
        an error in the progress callback -- nothing half-made is left.
        """
        target = Path(to)
        partial = target.with_name(target.name + ".part")
        sinks: list[IO[bytes]] = []

        def finish() -> None:
            sinks[0].close()
            partial.replace(target)

        def clear() -> None:
            for sink in sinks:
                sink.close()
            partial.unlink(missing_ok=True)  # already in its place when all went well

        # Not resent once the server has it: an export can take longer than the timeout to build.
        response = yield from self._exchange(method, _http.url(route, path), json=json, stream=True)
        try:
            total = int(response.headers.get("content-length") or 0)
            yield from on_disk(lambda: sinks.append(partial.open("wb")))
            with progress_of(progress, total, target.name) as advance:
                yield Save(response, sinks[0], advance)
            yield from on_disk(finish)
            return target
        except httpx.TransportError as exc:  # the connection dropped part way
            raise _http.unreachable(self.base_url, exc) from exc
        finally:
            yield from on_disk(clear)
            yield Close(response)

    def _staged(
        self, sources: Iterable[str | Path], upload_id: str | None, progress: Progress
    ) -> Steps[Staged]:
        """Plan an upload, open one unless ``upload_id`` resumes it, and send what is missing."""
        held = (
            one(
                UploadStatus,
                (yield from self._routed("GET", "/uploads/{upload_id}", {"upload_id": upload_id})),
            )
            if upload_id
            else None
        )
        # A missing path refuses before anything is made.
        plan = yield from on_disk(lambda: plan_upload(sources, held))
        if upload_id is None:
            upload_id = one(UploadCreated, (yield from self._routed("POST", "/uploads"))).upload_id
        try:
            return (yield from self._sent(upload_id, plan, progress))
        except VisioFirmError as refused:
            refused.context.setdefault("upload_id", upload_id)  # what to pass back to resume
            raise

    def _sent(self, upload_id: str, plan: UploadPlan, progress: Progress) -> Steps[Staged]:
        at = {"upload_id": upload_id}
        stored = plan.skipped
        rejected: list[RejectedFile] = []
        with progress_of(progress, plan.total, "upload") as advance:
            advance(plan.done)
            for batch in plan.batches:
                size, files = yield from on_disk(lambda batch=batch: (size_of(batch), opened("files", batch)))
                try:
                    # Storing the same files again changes nothing, so the batch may be resent.
                    answer = yield from self._routed(
                        "POST", "/uploads/{upload_id}/batch", at, files=files, resend=True
                    )
                finally:
                    close_all(files)
                result = one(BatchStored, answer)
                stored += len(result.stored)
                rejected += result.rejected
                advance(size)
            for path, start in plan.large:
                yield from self._sent_in_chunks(at, path, start, advance)
                stored += 1
        return Staged(upload_id=upload_id, stored=stored, rejected=rejected)

    def _sent_in_chunks(
        self, at: PathParams, path: Path, start: int, advance: Callable[[int], None]
    ) -> Steps[None]:
        fid, handle = yield from on_disk(lambda: (file_id(path), path.open("rb")))
        count = start
        with handle:
            handle.seek(start * _shared.UPLOAD_CHUNK_BYTES)
            while chunk := (yield from on_disk(lambda: handle.read(_shared.UPLOAD_CHUNK_BYTES))):
                yield from self._routed(
                    "PUT",
                    "/uploads/{upload_id}/chunks",
                    at,
                    data={"file_id": fid, "chunk_index": count, "filename": path.name},
                    files=[("chunk", (path.name, chunk))],
                    resend=True,  # a chunk sent twice is stored once, under its index
                )
                count += 1
                advance(len(chunk))
        form = {"file_id": fid, "filename": path.name, "total_chunks": count}
        yield from self._routed("POST", "/uploads/{upload_id}/files", at, data=form)


class SyncTransport(Transport):
    """Performs the steps by blocking."""

    _http: httpx.Client

    def _connection(self) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, headers=self._headers, timeout=self.timeout)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()

    @classmethod
    def sign_in(
        cls, base_url: str, username: str, password: str, *, code: str | None = None, timeout: float = 60.0
    ) -> Self:
        """A client signed in with a password, as a browser is, instead of with an access token.

        Only such a client can make tokens and change how the account signs
        in: ``with Client.sign_in(url, "ada", password) as me: me.create_token("CI")``.
        ``code`` is the authenticator's, when two-step sign-in is on.
        """
        client = cls(base_url, timeout=timeout)
        try:
            client._run(client._signed_in(username, password, code))
        except BaseException:
            client.close()
            raise
        return client

    def _run(self, steps: Steps[T]) -> T:
        """Perform each step, blocking, and hand its result or its error back."""
        failed: BaseException | None = None
        result: object = None
        while True:
            try:
                step = steps.send(result) if failed is None else steps.throw(failed)
            except StopIteration as done:
                return cast(T, done.value)
            try:
                result, failed = self._perform(step), None
            except BaseException as exc:  # noqa: BLE001 - the steps decide, and clean up after themselves
                failed = exc

    def _perform(self, step: Step) -> object:
        match step:
            case Send():
                return self._http.send(step.request, stream=step.stream)
            case Drain():
                step.response.read()
                step.response.close()
            case Save():
                for block in step.response.iter_bytes(BLOCK_BYTES):
                    step.sink.write(block)
                    step.advance(len(block))
            case Close():
                step.response.close()
            case Pause():
                time.sleep(step.seconds)
            case Disk():
                return step.action()
        return None

    def _call(
        self, method: str, route: str, /, path: PathParams | None = None, **sent: Unpack[Sent]
    ) -> JsonValue | bytes:
        """``route`` is the API's own template (``/projects/{name}``), filled from ``path``."""
        return self._run(self._routed(method, route, path, **sent))

    def _download(
        self,
        method: str,
        route: str,
        /,
        path: PathParams,
        *,
        to: str | Path,
        json: JsonValue = None,
        progress: Progress = False,
    ) -> Path:
        return self._run(self._saved(method, route, path, to=to, json=json, progress=progress))

    def _pause(self, seconds: float) -> None:
        time.sleep(seconds)

    def _on_disk(self, action: Callable[[], T]) -> T:
        return action()

    def request(
        self,
        method: str,
        path: str,
        *,
        params: _http.Query | None = None,
        json: JsonValue = None,
        data: _http.Form | None = None,
        files: _http.Files | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> JsonValue | bytes:
        """Any endpoint under ``/api/v1``, e.g. ``request("GET", "/projects")``.

        Returns the decoded JSON, a file's bytes, or None for an empty reply;
        refusals raise their typed exception.
        """
        steps = self._answer(
            method,
            _http.API + path,
            params=params,
            json=json,
            data=data,
            files=files,
            headers=headers,
            timeout=timeout,
        )
        return self._run(steps)


class _FileStream(httpx.AsyncByteStream):
    """A multipart body whose open files are read on a thread, a block at a time."""

    def __init__(self, parts: httpx.SyncByteStream) -> None:
        self._parts = parts

    async def __aiter__(self) -> AsyncIterator[bytes]:
        parts = iter(self._parts)
        while block := await asyncio.to_thread(_gathered, parts):
            yield block


def _gathered(parts: Iterator[bytes]) -> bytes:
    """The next parts of a body, up to a block, so a large one is not a thread switch per 64 kB."""
    block = bytearray()
    for part in parts:
        block += part
        if len(block) >= BLOCK_BYTES:
            break
    return bytes(block)


async def _on_a_thread(action: Callable[[], T]) -> T:
    """Run disk work on a thread, to its end even when cancelled: what cleans up must find it finished."""
    work = asyncio.ensure_future(asyncio.to_thread(action))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        await asyncio.wait([work])
        raise


class AsyncTransport(Transport):
    """Awaits the steps, the disk work on a thread."""

    _http: httpx.AsyncClient

    def _connection(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, headers=self._headers, timeout=self.timeout)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        await self.aclose()

    @classmethod
    async def sign_in(
        cls, base_url: str, username: str, password: str, *, code: str | None = None, timeout: float = 60.0
    ) -> Self:
        """A client signed in with a password, as a browser is, instead of with an access token.

        Only such a client can make tokens and change how the account signs
        in::

            async with await AsyncClient.sign_in(url, "ada", password) as me:
                await me.create_token("CI")

        ``code`` is the authenticator's, when two-step sign-in is on.
        """
        client = cls(base_url, timeout=timeout)
        try:
            await client._run(client._signed_in(username, password, code))
        except BaseException:
            await client.aclose()
            raise
        return client

    async def _run(self, steps: Steps[T]) -> T:
        """Perform each step, awaited, and hand its result or its error back."""
        failed: BaseException | None = None
        result: object = None
        while True:
            try:
                step = steps.send(result) if failed is None else steps.throw(failed)
            except StopIteration as done:
                return cast(T, done.value)
            try:
                result, failed = await self._perform(step), None
            except BaseException as exc:  # noqa: BLE001 - the steps decide, and clean up after themselves
                failed = exc

    async def _perform(self, step: Step) -> object:
        match step:
            case Send():
                if step.has_files and isinstance(step.request.stream, httpx.SyncByteStream):
                    step.request.stream = _FileStream(step.request.stream)
                return await self._http.send(step.request, stream=step.stream)
            case Drain():
                await step.response.aread()
                await step.response.aclose()
            case Save():
                async for block in step.response.aiter_bytes(BLOCK_BYTES):
                    await _on_a_thread(lambda block=block: step.sink.write(block))
                    step.advance(len(block))
            case Close():
                await step.response.aclose()
            case Pause():
                await asyncio.sleep(step.seconds)
            case Disk():
                return await _on_a_thread(step.action)
        return None

    async def _call(
        self, method: str, route: str, /, path: PathParams | None = None, **sent: Unpack[Sent]
    ) -> JsonValue | bytes:
        return await self._run(self._routed(method, route, path, **sent))

    async def _download(
        self,
        method: str,
        route: str,
        /,
        path: PathParams,
        *,
        to: str | Path,
        json: JsonValue = None,
        progress: Progress = False,
    ) -> Path:
        return await self._run(self._saved(method, route, path, to=to, json=json, progress=progress))

    async def _pause(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def _on_disk(self, action: Callable[[], T]) -> T:
        return await _on_a_thread(action)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: _http.Query | None = None,
        json: JsonValue = None,
        data: _http.Form | None = None,
        files: _http.Files | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> JsonValue | bytes:
        """Any endpoint under ``/api/v1``, e.g. ``request("GET", "/projects")``.

        Returns the decoded JSON, a file's bytes, or None for an empty reply;
        refusals raise their typed exception.
        """
        steps = self._answer(
            method,
            _http.API + path,
            params=params,
            json=json,
            data=data,
            files=files,
            headers=headers,
            timeout=timeout,
        )
        return await self._run(steps)
