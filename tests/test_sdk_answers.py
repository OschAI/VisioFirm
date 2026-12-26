"""What the SDK keeps to itself and what it believes, both clients: keys in no error, and only VisioFirm's answers."""

from __future__ import annotations

import io
import logging
import pickle
import threading
import traceback
import warnings
import zipfile
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError
from test_sdk_transport import ZIP, Server, ask, both, cars

from visiofirm.errors import (
    AuthenticationFailed,
    TooManyAttempts,
    Unreachable,
    ValidationFailed,
    VisioFirmError,
)
from visiofirm.schemas.base import Health, JobStatus
from visiofirm.sdk import AsyncClient, Client, MissingFilesWarning, _http
from visiofirm.sdk._http import MISSING_HEADER, Retry
from visiofirm.sdk.config import Credentials, ServerLogin
from visiofirm.sdk.models import Staged, one

clients = pytest.mark.parametrize("client_type", [Client, AsyncClient])
URL = "http://vf.test"


def archive(name: str = "a.txt", size: int = 10) -> bytes:
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as writing:
        writing.writestr(name, b"x" * size)
    return made.getvalue()


# ------------------------------------------------------------------------- keys
@clients
@pytest.mark.parametrize("given", ["vfp_SECRET\n", " vfp_SECRET\r\n", "vfp_SECRET"])
def test_a_key_is_stripped_wherever_it_comes_from(client_type, given, tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_URL", URL)
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "credentials.json"))
    found = [client_type(URL, api_key=given)]
    for name in ("VISIOFIRM_API_KEY", "VISIOFIRM_TOKEN"):
        monkeypatch.setenv(name, given)
        found.append(client_type.from_env())
        monkeypatch.delenv(name)
    (tmp_path / "credentials.json").write_text(
        Credentials.model_construct(servers={URL: ServerLogin.model_construct(token=given)}).model_dump_json()
    )
    found.append(client_type.from_env())
    assert [client._http.headers["Authorization"] for client in found] == ["Bearer vfp_SECRET"] * 4


def test_a_blank_key_in_the_environment_gives_way_to_the_stored_one(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_URL", URL)
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "credentials.json"))
    monkeypatch.setenv("VISIOFIRM_API_KEY", "\n")
    Credentials(servers={URL: ServerLogin(token="vfp_stored")}).save()
    assert Client.from_env()._http.headers["Authorization"] == "Bearer vfp_stored"


@both
@pytest.mark.parametrize("bad", ["vfp_SEC\nRET", "vfp_SECRÉT", "vfp_SEC\x00RET"])
def test_a_key_no_header_can_carry_is_refused_and_not_shown(kind, bad, caplog):
    caplog.set_level(logging.DEBUG)
    client_type = Client if kind == "blocking" else AsyncClient
    server = Server(lambda request: httpx.Response(200, json={}))
    for use in (
        lambda: client_type(URL, api_key=bad),
        lambda: ask(
            kind,
            server,
            lambda client: client.request("GET", "/x", headers={"Authorization": f"Bearer {bad}"}),
        ),
    ):
        with pytest.raises(ValidationFailed) as refused:
            use()
        error: BaseException | None = refused.value
        while error is not None:  # and what it came from
            assert "vfp_SEC" not in repr(error) + str(getattr(error, "context", "")) + str(vars(error))
            error = error.__cause__ or error.__context__
        assert "vfp_SEC" not in "".join(traceback.format_exception_only(refused.value))
    assert "vfp_SEC" not in caplog.text and server.bodies == []


def test_stored_tokens_are_not_shown(tmp_path, monkeypatch):
    stored = Credentials(servers={URL: ServerLogin(token="vfp_SECRET")})
    assert "vfp_SECRET" not in repr(stored) and "vfp_SECRET" in stored.model_dump_json()
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "credentials.json"))
    for wrong in (
        '{"servers": {"a": "vfp_SECRET"}}',
        '{"servers": {"a": {"token": ["vfp_SECRET"]}}}',
        '["vfp_SECRET"',
    ):
        (tmp_path / "credentials.json").write_text(wrong)
        with pytest.raises(ValidationError) as refused:
            Credentials.load()
        assert "SECRET" not in str(refused.value)


def test_credentials_that_are_a_link_stay_one(tmp_path, monkeypatch):
    kept, link = tmp_path / "kept" / "credentials.json", tmp_path / "credentials.json"
    kept.parent.mkdir()
    kept.write_text("{}")
    link.symlink_to(kept)
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(link))
    Credentials(default=URL).save()
    assert link.is_symlink() and URL in kept.read_text()


@both
def test_a_password_in_the_address_is_not_shown(kind):
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = (Client if kind == "blocking" else AsyncClient)("http://ada:hunter2@vf.test/base")
    assert repr(client).endswith("Client('http://***@vf.test/base')")

    def use(asked: Client | AsyncClient) -> object:
        asked.base_url = client.base_url
        return asked.request("GET", "/x")

    with pytest.raises(Unreachable) as gone:
        ask(kind, Server(down), use, retries=0)
    assert "hunter2" not in str(gone.value) + str(gone.value.context)


# ---------------------------------------------------------------------- answers
SIGN_IN = {
    "redirect": lambda: httpx.Response(
        302, headers={"location": "https://sso.test/login?token=SECRET"}, text="moved"
    ),
    "page": lambda: httpx.Response(200, html="<html>Sign in</html>"),
    "json that is none": lambda: httpx.Response(
        200, headers={"content-type": "application/json"}, text="{oops"
    ),
}


@both
@pytest.mark.parametrize("answer", SIGN_IN.values(), ids=SIGN_IN)
def test_an_answer_that_is_not_visiofirms_says_so(kind, answer):
    """It was pydantic's error, or none."""
    for use in (lambda client: client.me(), lambda client: client.request("GET", "/me")):
        server = Server(lambda request: answer())
        with pytest.raises(Unreachable, match="http://vf.test") as refused:
            ask(kind, server, use)
        assert len(server.bodies) == 1 and "SECRET" not in str(refused.value) + str(refused.value.context)


whole = archive()
WRONG = {
    "redirect": SIGN_IN["redirect"],
    "page": SIGN_IN["page"],
    "no content": lambda: httpx.Response(204),
    "page called a zip": lambda: httpx.Response(200, headers=ZIP, content=b"<html>Sign in</html>"),
    "zip called a page": lambda: httpx.Response(200, headers={"content-type": "text/html"}, content=whole),
    "half a zip": lambda: httpx.Response(200, headers=ZIP, stream=httpx.ByteStream(whole[: len(whole) // 2])),
    "shorter than said": lambda: httpx.Response(
        200, headers=ZIP | {"content-length": str(len(whole) + 5)}, stream=httpx.ByteStream(whole)
    ),
}


@both
@pytest.mark.parametrize("answer", WRONG.values(), ids=WRONG)
def test_a_wrong_download_leaves_the_file_that_was_there(kind, answer, tmp_path):
    target = tmp_path / "a.zip"
    target.write_bytes(b"last week's")
    with pytest.raises(Unreachable):
        ask(kind, Server(lambda request: answer()), lambda client: cars(client).export("coco", to=target))
    assert target.read_bytes() == b"last week's" and list(tmp_path.iterdir()) == [target]


@both
def test_a_right_download_is_put_in_place_with_the_usual_rights(kind, tmp_path):
    target, usual = tmp_path / "a.zip", tmp_path / "usual"
    usual.touch()
    server = Server(lambda request: httpx.Response(200, headers=ZIP, content=whole))
    assert ask(kind, server, lambda client: cars(client).export("coco", to=target)) == target
    assert target.read_bytes() == whole and target.stat().st_mode == usual.stat().st_mode


def test_two_downloads_to_one_place_do_not_mix(tmp_path):
    """They wrote to one ``.part``: a file of both, or no file for one."""
    target, meet = tmp_path / "a.zip", threading.Barrier(2, timeout=10)
    bodies = [archive("b", 3_000_000), archive("s", 2_000_000)]
    failed: list[BaseException] = []

    class Together(httpx.SyncByteStream):
        def __init__(self, body: bytes) -> None:
            self.body = body

        def __iter__(self):
            for start in range(0, 3):
                meet.wait()
                yield self.body[start * 1024 * 1024 : (start + 1) * 1024 * 1024 if start < 2 else None]

    def download(body: bytes) -> None:
        server = Server(lambda request: httpx.Response(200, headers=ZIP, stream=Together(body)))
        try:
            ask("blocking", server, lambda client: cars(client).export("coco", to=target))
        except BaseException as exc:
            failed.append(exc)

    threads = [threading.Thread(target=download, args=(body,)) for body in bodies]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not failed and target.read_bytes() in bodies and list(tmp_path.iterdir()) == [target]


MISSING = {MISSING_HEADER: '{"count": 1, "names": ["b.png"]}'}


@both
def test_the_warning_of_missing_files_points_at_the_script(kind, tmp_path):
    server = Server(lambda request: httpx.Response(200, headers=ZIP | MISSING, content=whole))
    with pytest.warns(MissingFilesWarning) as said:
        ask(kind, server, lambda client: cars(client).export("coco", to=tmp_path / "a.zip"))
    assert "visiofirm/sdk" not in Path(said[0].filename).as_posix()


@both
def test_a_warning_made_an_error_closes_the_download(kind, tmp_path):
    closed: list[bool] = []

    class Body(httpx.ByteStream):
        def close(self) -> None:
            closed.append(True)

        async def aclose(self) -> None:
            closed.append(True)

    server = Server(lambda request: httpx.Response(200, headers=ZIP | MISSING, stream=Body(whole)))
    with warnings.catch_warnings(), pytest.raises(MissingFilesWarning):
        warnings.simplefilter("error", MissingFilesWarning)
        ask(kind, server, lambda client: cars(client).export("coco", to=tmp_path / "a.zip"))
    assert closed and list(tmp_path.iterdir()) == []


def test_a_staged_upload_can_be_pickled():
    staged = Staged(upload_id="u1", stored=1, rejected=[])
    assert pickle.loads(pickle.dumps(staged)) == staged


@pytest.mark.parametrize("answer", [Health, JobStatus])
def test_an_answer_can_be_pickled(answer):
    body = (
        {"status": "ok", "version": "2", "new": 1}
        if answer is Health
        else {"id": "j", "kind": "export", "state": "running", "progress": 0}
    )
    found = one(answer, body)
    again = pickle.loads(pickle.dumps(found))
    assert again == found and type(again) is type(found)


# ---------------------------------------------- what no test noticed when broken
@both
def test_a_request_has_the_time_it_was_given(kind):
    allowed: list[float] = []

    def answer(request: httpx.Request) -> httpx.Response:
        allowed.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={})

    ask(kind, Server(answer), lambda client: client.request("GET", "/x", timeout=7.0), timeout=3.0)
    ask(kind, Server(answer), lambda client: client.request("GET", "/x"), timeout=3.0)
    assert allowed == [7.0, 3.0]


@both
@pytest.mark.parametrize("lost", ["answer", "gateway"])
def test_a_chunk_is_sent_again_when_its_answer_is_lost(kind, lost, tmp_path, monkeypatch):
    from visiofirm.sdk import _shared

    monkeypatch.setattr(_shared, "UPLOAD_CHUNK_BYTES", 10)
    (tmp_path / "a.png").write_bytes(b"x" * 15)
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path.rpartition("/")[2])
        if sent.count("chunks") == 1 and sent[-1] == "chunks":
            if lost == "answer":
                raise httpx.ReadTimeout("lost")
            return httpx.Response(502)
        return httpx.Response(200, json={"upload_id": "u1"})

    ask(kind, Server(answer), lambda client: client.upload([tmp_path / "a.png"]))
    assert sent == ["uploads", "chunks", "chunks", "chunks", "files"]


def test_a_server_cannot_make_the_client_wait_for_an_hour():
    for asked in ("3600", format_datetime(datetime.now(UTC) + timedelta(hours=1))):
        assert Retry().delay(0, httpx.Response(503, headers={"Retry-After": asked})) == 60.0


def test_retry_after_may_be_a_date():
    asked = format_datetime(datetime.now(UTC) + timedelta(seconds=20))
    assert 15 < Retry(backoff=0.05).delay(0, httpx.Response(503, headers={"Retry-After": asked})) <= 20
    assert Retry(backoff=0.0).delay(0, httpx.Response(503, headers={"Retry-After": "soon"})) == 0.0


@both
def test_too_many_attempts_says_how_long_to_wait(kind):
    refusal = {"error": "too_many_attempts", "detail": "Wait"}
    server = Server(lambda request: httpx.Response(429, json=refusal, headers={"Retry-After": "30"}))
    with pytest.raises(VisioFirmError) as refused:
        ask(kind, server, lambda client: client.me())
    assert refused.value.retry_after == 30 and isinstance(refused.value, TooManyAttempts)


@both
def test_a_client_that_could_not_sign_in_is_closed(kind, monkeypatch):
    import asyncio

    client_type, http = (Client, httpx.Client) if kind == "blocking" else (AsyncClient, httpx.AsyncClient)
    made = http(base_url=URL, transport=Server(lambda request: httpx.Response(200)))
    monkeypatch.setattr(client_type, "_connection", lambda self: made)
    with pytest.raises(AuthenticationFailed):
        found = client_type.sign_in(URL, "ada", "wrong")
        if kind == "async":
            asyncio.run(found)
    assert made.is_closed


@pytest.mark.parametrize("status", [404, 405, 422])
def test_a_refusal_of_an_older_server_says_that_it_is_older(status):
    """1.6.1 answered new fields with "Extra inputs are not permitted", and nobody knew why."""
    said = {"error": "invalid_request", "detail": "stage: Extra inputs are not permitted"}
    older = _http.error(httpx.Response(status, json=said))
    assert older.detail.startswith(said["detail"]) and "VisioFirm 1.x" in older.detail
    ours = _http.error(httpx.Response(status, json=said, headers={"X-VisioFirm-Version": "2.0.0"}))
    assert ours.detail == said["detail"]
