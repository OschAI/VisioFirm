"""The conversation with the server: requests with their retries, streamed downloads, and uploads."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from functools import partial
from io import BytesIO
from pathlib import Path
from types import TracebackType
from typing import IO, NoReturn, Self, TypeVar, Unpack
from uuid import uuid4
from zipfile import is_zipfile

import httpx
from pydantic import JsonValue

from visiofirm.core.addresses import shown
from visiofirm.errors import AuthenticationFailed, VisioFirmError
from visiofirm.schemas.uploads import BatchStored, RejectedFile, UploadCreated, UploadStatus
from visiofirm.sdk import _shared
from visiofirm.sdk._http import (
    READS,
    Files,
    Form,
    Json,
    PathParams,
    Query,
    Retry,
    Sent,
    bearer,
    by_hand,
    carried,
    decode,
    error,
    expect_zip,
    query,
    something_else,
    unreachable,
    url,
    warn_of_missing,
)
from visiofirm.sdk._shared import (
    OpenFile,
    Progress,
    UploadPlan,
    close_all,
    file_id,
    name_upload,
    opened,
    plan_upload,
    progress_of,
    size_of,
)
from visiofirm.sdk._waits import BLOCK_BYTES, AsyncWaits
from visiofirm.sdk.config import from_environment
from visiofirm.sdk.models import Staged, one
from visiofirm.version import __version__

T = TypeVar("T")
SIGN_IN, SECOND_STEP = "/auth/login", "/auth/2fa"  # the sign-in pages, outside /api/v1
SESSION_COOKIE, PENDING_COOKIE = "access_token", "vf_2fa"


# What a stopped upload may take to remove, on the way out.
LEAVING_SECONDS = 2.0


class AsyncTransport:
    """What a client knows about its server, and each kind of request it makes."""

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
        self.retry = Retry(retries, backoff)
        self._headers = {"User-Agent": user_agent, **bearer(api_key)}
        self._http = self._connection()

    def _connection(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, headers=self._headers, timeout=self.timeout)

    @classmethod
    def from_env(cls, *, timeout: float = 60.0, retries: int = 3) -> Self:
        """``VISIOFIRM_URL`` and ``VISIOFIRM_API_KEY``, else the server and token ``visiofirm login`` stored."""
        url, token = from_environment()
        return cls(url, api_key=token, timeout=timeout, retries=retries)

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
            await client._sign_in(username, password, code)
        except BaseException:
            await client.aclose()
            raise
        return client

    def __repr__(self) -> str:
        return f"{type(self).__name__}({shown(self.base_url)!r})"

    def __reduce__(self) -> NoReturn:
        raise TypeError(
            f"{type(self).__name__} is a connection with a token, which cannot be pickled, nor can what holds it: "
            "make one in each process"
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Query | None = None,
        json: JsonValue = None,
        data: Form | None = None,
        files: Files | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> JsonValue | bytes:
        """Any endpoint under ``/api/v1``, e.g. ``request("GET", "/projects")``.

        Returns the decoded JSON, a file's bytes, or None for an empty reply;
        refusals raise their typed exception.
        """
        answer = await self._exchange(
            method,
            by_hand(path),
            params=params,
            json=json,
            data=data,
            files=files,
            headers=headers,
            timeout=timeout,
        )
        return decode(answer)

    async def _call(
        self, method: str, route: str, /, path: PathParams | None = None, **sent: Unpack[Sent]
    ) -> JsonValue | bytes:
        """``route`` is the API's own template (``/projects/{name}``), filled from ``path``."""
        return decode(await self._exchange(method, url(route, path or {}), **sent))

    async def _exchange(
        self, method: str, url: str, *, stream: bool = False, **sent: Unpack[Sent]
    ) -> httpx.Response:
        """One request, retried while that is safe; a refusal raises its typed error.
        ``stream`` leaves the body of the answer to be read, and the answer to be closed."""
        timeout, resend, files = sent.get("timeout"), sent.get("resend"), sent.get("files")
        request = self._http.build_request(
            method,
            url,
            params=query(sent.get("params")),
            json=sent.get("json"),
            data=sent.get("data"),
            files=files,
            headers=carried(sent.get("headers")),
            timeout=self.timeout if timeout is None else timeout,
        )
        if files:
            request = AsyncWaits.sendable(request)
        resend = method in READS if resend is None else resend
        attempt = 0
        while True:
            try:
                response = await self._http.send(request, stream=stream)
                pause = self.retry.wait(attempt, resend=resend, answer=response)
                if pause is None and not response.is_error:
                    return response
                try:
                    await response.aread()  # what a streamed refusal says
                finally:
                    await response.aclose()
                if pause is None:
                    raise error(response)
            except httpx.TransportError as exc:
                pause = self.retry.wait(attempt, resend=resend, answer=exc)
                if pause is None:
                    raise unreachable(self.base_url, exc) from exc
            await self._pause(pause)
            attempt += 1

    async def _pause(self, seconds: float) -> None:
        await AsyncWaits.pause(seconds)

    async def _on_disk(self, action: Callable[[], T]) -> T:
        return await AsyncWaits.on_disk(action)

    @asynccontextmanager
    async def _opened(self, field: str, paths: Sequence[Path]) -> AsyncIterator[list[OpenFile]]:
        """The multipart parts that send ``paths``: closed however it ends, also when it is cancelled
        while they are being opened."""
        files: list[OpenFile] = []
        try:
            await self._on_disk(lambda: files.extend(opened(field, paths)))
            yield files
        finally:
            close_all(files)

    async def _sign_in(self, username: str, password: str, code: str | None) -> None:
        """Sign in as the login page does; the session cookie stays with this client."""
        form: Form = {"identifier": username, "password": password}
        await self._exchange("POST", SIGN_IN, data=form)
        if PENDING_COOKIE in self._http.cookies:
            if code is None:
                raise AuthenticationFailed(
                    "This account uses two-step sign-in: pass its code (or a recovery code)",
                    reason="two_factor",
                )
            await self._exchange("POST", SECOND_STEP, data={"code": code})
        if SESSION_COOKIE not in self._http.cookies:
            raise AuthenticationFailed("Sign-in failed: wrong username, email, password or code")

    async def _download(
        self,
        method: str,
        route: str,
        /,
        path: PathParams,
        *,
        to: str | Path,
        json: Json = None,
        progress: Progress = False,
    ) -> Path:
        """Stream an archive to ``to``, written beside it first and put there when it is whole.

        However it ends -- a dropped connection, a cancelled task, a timeout,
        an error in the progress callback -- nothing half-made is left.
        """
        target = Path(to)
        partial_file = target.with_name(f"{target.name}.{uuid4().hex[:8]}.part")
        sinks: list[IO[bytes]] = []

        def finish() -> None:
            sinks[0].close()
            as_said = not total or partial_file.stat().st_size == total
            if not is_zipfile(partial_file) or not (as_said or "content-encoding" in response.headers):
                raise something_else(response, "with an archive that is not whole")
            partial_file.replace(target)

        def clear() -> None:
            for sink in sinks:
                sink.close()
            partial_file.unlink(missing_ok=True)  # already in its place when all went well

        # Not resent once the server has it: an export can take longer than the timeout to build.
        response = await self._exchange(method, url(route, path), json=json, stream=True)
        total = int(response.headers.get("content-length") or 0)
        try:
            expect_zip(response)
            warn_of_missing(response)
            await self._on_disk(lambda: sinks.append(partial_file.open("xb")))
            with progress_of(progress, total, target.name) as advance:
                async for block in response.aiter_bytes(BLOCK_BYTES):
                    await self._on_disk(partial(sinks[0].write, block))
                    advance(len(block))
            await self._on_disk(finish)
            return target
        except httpx.TransportError as exc:  # the connection dropped part way
            raise unreachable(self.base_url, exc) from exc
        finally:
            try:
                await self._on_disk(clear)
            finally:
                await response.aclose()

    async def _stage(
        self,
        sources: Iterable[str | Path],
        upload_id: str | None,
        progress: Progress,
        *,
        keep: bool = True,
    ) -> Staged:
        """Plan an upload, open one unless ``upload_id`` resumes it, and send what is missing.

        Stopped part way, one that is not to ``keep`` is removed; one that stays is named in the exception.
        """
        held = None
        if upload_id:
            found = await self._call("GET", "/uploads/{upload_id}", {"upload_id": upload_id})
            held = one(UploadStatus, found)
        # A missing path refuses before anything is made.
        plan = await self._on_disk(lambda: plan_upload(sources, held))
        if upload_id is None:
            upload_id = one(UploadCreated, await self._call("POST", "/uploads")).upload_id
        try:
            return await self._send_planned(upload_id, plan, progress)
        except VisioFirmError as refused:
            refused.context.setdefault("upload_id", upload_id)  # what to pass back to resume
            raise
        except BaseException as stopped:  # Ctrl-C, a cancelled task, the progress callback
            if keep or not await self._removed(upload_id):
                name_upload(stopped, upload_id)
            raise

    async def _removed(self, upload_id: str) -> bool:
        """Whether an upload could be removed at once, by one short request: its sender is leaving."""
        try:
            at = url("/uploads/{upload_id}", {"upload_id": upload_id})
            answer = await self._http.request("DELETE", at, timeout=LEAVING_SECONDS)
            return answer.is_success
        except BaseException:  # also when stopped again: the caller raises what stopped it first
            return False

    async def _send_planned(self, upload_id: str, plan: UploadPlan, progress: Progress) -> Staged:
        at = {"upload_id": upload_id}
        stored = plan.skipped
        rejected: list[RejectedFile] = []
        with progress_of(progress, plan.total, "upload") as advance:
            advance(plan.done)
            for batch in plan.batches:
                size = await self._on_disk(partial(size_of, batch))
                async with self._opened("files", batch) as files:
                    # Storing the same files again changes nothing, so the batch may be resent.
                    answer = await self._call(
                        "POST", "/uploads/{upload_id}/batch", at, files=files, resend=True
                    )
                result = one(BatchStored, answer)
                stored += len(result.stored)
                rejected += result.rejected
                advance(size)
            for path, start in plan.large:
                await self._send_in_chunks(at, path, start, advance)
                stored += 1
        return Staged(upload_id=upload_id, stored=stored, rejected=rejected)

    async def _send_in_chunks(
        self, at: PathParams, path: Path, start: int, advance: Callable[[int], None]
    ) -> None:
        fid = await self._on_disk(partial(file_id, path))
        count = start
        async with self._opened("chunk", [path]) as [(_, (_, handle))]:
            handle.seek(start * _shared.UPLOAD_CHUNK_BYTES)
            while chunk := await self._on_disk(partial(handle.read, _shared.UPLOAD_CHUNK_BYTES)):
                form: Form = {"file_id": fid, "chunk_index": count, "filename": path.name}
                # Closed, it lets go of the chunk, which httpx keeps until the garbage is collected.
                with BytesIO(chunk) as body:
                    part: Files = [("chunk", (path.name, body))]
                    # A chunk sent twice is stored once, under its index.
                    await self._call(
                        "PUT", "/uploads/{upload_id}/chunks", at, data=form, files=part, resend=True
                    )
                count += 1
                advance(len(chunk))
        whole: Form = {"file_id": fid, "filename": path.name, "total_chunks": count}
        await self._call("POST", "/uploads/{upload_id}/files", at, data=whole)
