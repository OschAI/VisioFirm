"""What the SDK gained to reach every REST option, on the blocking client and the async one alike.

Each test runs twice: ``kind`` is the class the client comes from, and ``got`` awaits
an answer when there is something to await.
"""

from __future__ import annotations

import asyncio
import inspect
import io
import json
import subprocess
import time
from pathlib import Path

import httpx
import numpy as np
import pyotp
import pytest
from fake_llm import FakeLLM
from live_server import serving
from PIL import Image

import visiofirm
from visiofirm import AsyncClient, Client
from visiofirm.config import PROJECTS_FOLDER
from visiofirm.errors import AuthenticationFailed, VisioFirmError

pytestmark = pytest.mark.slow

PASSWORD = "pw-long-enough"
BOX = {"label": "car", "bbox": [2, 3, 10, 12]}


async def got(answer):
    return await answer if inspect.isawaitable(answer) else answer


def both(test):
    """Run an ``async def test(kind, ...)`` on the blocking and on the async client."""

    def run(kind, **fixtures):
        asyncio.run(test(kind, **fixtures))

    names = [name for name in inspect.signature(test).parameters if name != "kind"]
    run.__signature__ = inspect.Signature(
        [inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY) for name in ("kind", *names)]
    )
    run.__name__, run.__doc__ = test.__name__, test.__doc__
    return pytest.mark.parametrize("kind", [Client, AsyncClient], ids=["sync", "async"])(run)


async def close(client) -> None:
    await got(client.aclose() if isinstance(client, AsyncClient) else client.close())


def account(prefix: str, kind: type) -> tuple[str, str, int]:
    """A fresh account: its name, API key and id."""
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username

    name = f"{prefix}{'async' if kind is AsyncClient else 'sync'}"
    create_user("Sdk", "Reach", name, f"{name}@sdk.test", PASSWORD, "acme")
    user_id = get_user_by_username(name).id
    return name, generate_api_key(user_id), user_id


@pytest.fixture(scope="module")
def url():
    from visiofirm.accounts.user import init_db

    init_db()
    with serving(visiofirm.create_app()) as address:
        yield address


def photos(folder: Path, count: int = 3) -> Path:
    folder.mkdir()
    for i in range(count):
        Image.fromarray(np.full((40, 50, 3), 60 * i, np.uint8)).save(folder / f"p{i}.png")
    return folder


# ------------------------------------------------------------------ the account
@both
async def test_a_password_sign_in_makes_tokens_and_a_token_cannot(kind, url):
    name, key, _ = account("tok", kind)
    me = await got(kind.sign_in(url, name, PASSWORD))
    made = await got(me.create_token("CI", scopes=["read"], expires_in_days=7))
    assert made.token.startswith("vfp_") and made.scopes == ["read"]
    assert (await got(me.me())).username == name

    narrow = kind(url, api_key=made.token)
    assert (await got(narrow.me())).username == name
    for refused in (
        lambda: narrow.create_token("Broader"),
        lambda: narrow.change_password(PASSWORD, "another-long-one"),
        lambda: narrow.create_api_key(),
        lambda: narrow.enrol_two_factor(),
        lambda: narrow.sign_out_others(),
    ):
        with pytest.raises(VisioFirmError):
            await got(refused())

    second = await got(kind.sign_in(url, name, PASSWORD))
    assert await got(me.sign_out_others()) >= 1
    with pytest.raises(AuthenticationFailed):
        await got(second.me())
    fresh = await got(me.create_api_key())
    with pytest.raises(AuthenticationFailed):
        await got(kind(url, api_key=key).me())
    assert (await got(kind(url, api_key=fresh).me())).username == name
    await got(me.change_password(PASSWORD, "another-long-one"))
    with pytest.raises(AuthenticationFailed):
        await got(kind.sign_in(url, name, PASSWORD))
    for client in (me, narrow, second):
        await close(client)


@both
async def test_two_step_sign_in_from_start_to_end(kind, url):
    name, *_ = account("two", kind)
    me = await got(kind.sign_in(url, name, PASSWORD))
    assert not (await got(me.two_factor())).enabled and await got(me.passkeys()) == []
    enrolment = await got(me.enrol_two_factor())
    codes = await got(me.confirm_two_factor(pyotp.TOTP(enrolment.secret).now()))
    assert (await got(me.two_factor())).enabled and len(codes) > 1
    with pytest.raises(AuthenticationFailed, match="two-step") as refused:
        await got(kind.sign_in(url, name, PASSWORD))
    assert refused.value.context["reason"] == "two_factor"
    with pytest.raises(AuthenticationFailed):
        await got(kind.sign_in(url, name, PASSWORD, code="000000"))
    again = await got(kind.sign_in(url, name, PASSWORD, code=codes[0]))
    assert (await got(again.me())).username == name
    assert set(await got(me.new_recovery_codes(PASSWORD))).isdisjoint(codes)
    assert not (await got(me.disable_two_factor(PASSWORD))).enabled
    with pytest.raises(VisioFirmError):
        await got(me.rename_passkey(1, "Laptop"))
    with pytest.raises(VisioFirmError):
        await got(me.delete_passkey(1))
    await close(me)
    await close(again)


@both
async def test_an_administrator_makes_admin_tokens(kind, url):
    from visiofirm.accounts.administrators import admins, set_admins

    name, key, user_id = account("boss", kind)
    before = admins()
    set_admins([*before, user_id])
    try:
        me = await got(kind.sign_in(url, name, PASSWORD))
        made = await got(me.admin.create_token("Metrics", expires_in_days=30))
        assert made.token and made.id in {token.id for token in await got(me.admin.tokens())}
        assert all(org.bytes == 0 for org in await got(me.admin.orgs(include_bytes=False)))
        with pytest.raises(VisioFirmError):
            await got(kind(url, api_key=key).admin.create_token("From a token"))
        await close(me)
    finally:
        set_admins(before)


# ------------------------------------------------------------------ the assistant
@both
async def test_the_assistant_answers_through_its_own_endpoint(kind, url, tmp_path, monkeypatch):
    from visiofirm.accounts.administrators import admins, set_admins

    _name, key, user_id = account("chat", kind)
    before = admins()
    set_admins([*before, user_id])  # only an administrator may add an endpoint on this machine
    monkeypatch.setenv("HOME", str(tmp_path))
    try:
        with FakeLLM() as llm:
            vf = kind(url, api_key=key)
            chat = vf.assistant
            assert not (await got(chat.status())).configured
            made = await got(chat.add_provider("Local", llm.base_url, "fake-vision", api_key="sk-x"))
            assert made.has_key and "sk-x" not in made.model_dump_json()
            assert (await got(chat.update_provider(made.id, name="Mine"))).name == "Mine"
            assert await got(chat.provider_models(made.id)) == ["fake-vision"]
            assert (await got(chat.test_provider(made.id))).ok

            talk = await got(chat.start(title="Hello"))
            sent = await got(chat.say(talk.id, "Which projects do I have?"))
            deadline = time.time() + 20
            while time.time() < deadline:
                heard = await got(chat.messages(talk.id, after=sent.seq, wait=2))
                if heard.messages and not (await got(chat.session(talk.id))).running:
                    break
            assert any(message.role == "assistant" for message in heard.messages)
            assert talk.id in {session.id for session in await got(chat.sessions())}
            assert (await got(chat.usage())).total.calls >= 1
            assert await got(chat.stop(talk.id)) is False  # it had finished
            with pytest.raises(VisioFirmError):
                await got(chat.decide(talk.id, "no-such-call", approve=True))
            await got(chat.delete(talk.id))
            assert talk.id not in {session.id for session in await got(chat.sessions())}
            await got(chat.delete_provider(made.id))
            assert await got(chat.providers()) == []
            await close(vf)
    finally:
        set_admins(before)


@both
async def test_mcp_access_is_switched_on_in_a_browser_session_only(kind, url, tmp_path, monkeypatch):
    from visiofirm.agent import mcp_setup

    def installer(argv, *_args, **_kwargs):
        listed = [
            {"id": "codex", "name": "Codex", "detected": False, "kind": "cli", "snippet": "codex mcp add"}
        ]
        return subprocess.CompletedProcess(argv, 0, json.dumps(listed), "")

    # visiofirm-mcp is a package of its own, which this machine may not have.
    monkeypatch.setattr(mcp_setup, "command", lambda: ["visiofirm-mcp"])
    monkeypatch.setattr(mcp_setup, "_run", installer)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VISIOFIRM_MCP_HOME", str(tmp_path))

    name, key, _user_id = account("mcp", kind)
    vf = kind(url, api_key=key)
    chat = vf.assistant
    assert [client.id for client in (await got(chat.mcp())).clients] == ["codex"]
    for browser_only in (lambda: chat.set_mcp(True), lambda: chat.connect_mcp(["codex"])):
        with pytest.raises(VisioFirmError):
            await got(browser_only())
    me = await got(kind.sign_in(url, name, PASSWORD))
    assert await got(me.assistant.set_mcp(True)) is True
    shown = await got(me.assistant.mcp_snippets(token_name="Laptop"))
    assert shown.token.startswith("vfp_")
    assert await got(me.assistant.set_mcp(False)) is False
    await close(me)
    await close(vf)


# ------------------------------------------------------------------ the project
@both
async def test_the_layout_position_and_style_of_a_project(kind, url, tmp_path):
    _, key, _ = account("view", kind)
    vf = kind(url, api_key=key)
    assert await got(vf.suggest_project_name())
    folder = photos(tmp_path / "in")
    project = await got(vf.create_project(None, setup_type="Bounding Box", classes=["car"], files=[folder]))
    assert await got(project.image_position("p1.png", order="name")) == 1
    assert await got(project.image_position("p1.png", {"has_class": "car"})) is None
    saved = await got(project.set_grid_view(columns=["filename", "objects"], per_row=4, sort="-updated"))
    assert saved == await got(project.grid_view()) and saved.per_row == 4
    await got(project.set_annotation_style({"defaults": {"strokeWidth": 5}}))

    first = await got(project.save_annotations("p0.png", [BOX], mark_reviewed=False, draft=True))
    assert first.saved == 1
    drawn = await got(project.render("p0.png", numbered=False))
    assert Image.open(io.BytesIO(drawn)).size == (50, 40)
    await got(project.assign(["p2.png"], [(await got(vf.me())).username]))
    queued = project.images({"queue": "annotate"})
    names = (
        [image.filename async for image in queued] if kind is AsyncClient else [i.filename for i in queued]
    )
    assert "p2.png" in names
    await close(vf)


@both
async def test_predictions_take_every_filter_the_api_has(kind, url, tmp_path):
    _, key, _ = account("pred", kind)
    vf = kind(url, api_key=key)
    folder = photos(tmp_path / "in")
    project = await got(
        vf.create_project(f"P{kind.__name__}", setup_type="Bounding Box", classes=["car"], files=[folder])
    )
    for i in range(3):
        await got(project.save_predictions(f"p{i}.png", [{**BOX, "confidence": 0.9}], origin=f"model-{i}"))
    ids = [p.id for p in (await got(project.annotations("p0.png"))).predictions]
    would = await got(project.accept_predictions(annotation_ids=ids, dry_run=True))
    assert would.would_accept == 1
    assert (await got(project.discard_predictions(origin="model-2"))).deleted == 1
    run_id = (await got(project.runs()))[-1].id
    assert (await got(project.relabel("car", run_id=run_id, dry_run=True))).would_change is not None
    assert (await got(project.accept_predictions(annotation_ids=ids, task="box"))).accepted == 1
    assert (await got(project.class_balance(task="box"))).instances == 1
    await got(project.flag("p1.png", "Look"))
    assert await got(project.flags(image="p0.png")) == []
    assert len(await got(project.flags(image="p1.png"))) == 1
    await close(vf)


@both
async def test_depth_preview_and_cloud(kind, url, tmp_path, monkeypatch):
    from visiofirm.inference import depth

    def flat(image, *, model=depth.DEFAULT_MODEL, device=None):
        return depth.DepthMap(data=np.full(image.shape[:2], 4.0, np.float32), model=model)

    monkeypatch.setattr(depth, "estimate", flat)
    _, key, _ = account("deep", kind)
    vf = kind(url, api_key=key)
    folder = photos(tmp_path / "in", 1)
    project = await got(
        vf.create_project(f"D{kind.__name__}", setup_type="3D Bounding Box", classes=["box"], files=[folder])
    )
    assert (await got(project.camera("p0.png"))).has_depth is False, "nothing is estimated by asking"
    await got(project.depth("p0.png"))
    assert (await got(project.camera("p0.png"))).has_depth is True
    # Its file gone, or no picture any more, the map would have to be estimated again.
    [stored] = Path(PROJECTS_FOLDER).glob(f"D{kind.__name__}/depth/*.png")
    kept = stored.read_bytes()
    stored.write_bytes(b"cut off")
    assert (await got(project.camera("p0.png"))).has_depth is False
    stored.unlink()
    assert (await got(project.camera("p0.png"))).has_depth is False
    stored.write_bytes(kept)
    preview = Image.open(io.BytesIO(await got(project.depth_preview("p0.png"))))
    assert preview.size == (50, 40)
    cloud = await got(project.point_cloud("p0.png", stride=2))
    assert len(cloud) == 25 * 20 and np.allclose(cloud.points[:, 2], 4.0)
    assert cloud.colours.shape == cloud.points.shape and cloud.faces is None
    assert (await got(project.camera("p0.png", hfov=70))).hfov_degrees == pytest.approx(70)
    assert len(await got(project.point_cloud("p0.png", max_depth=1.0))) == 0
    await close(vf)


@both
async def test_a_scene_as_points(kind, url, tmp_path):
    from scene_fixtures import ply_bytes, room

    from visiofirm.services.scenes import support

    if support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    _, key, _ = account("scan", kind)
    vf = kind(url, api_key=key)
    points, colours = room(4000)
    (tmp_path / "room.ply").write_bytes(ply_bytes(points, colours))
    project = await got(
        vf.create_project(
            f"S{kind.__name__}",
            setup_type="3D Scene",
            classes=["crate"],
            files=[tmp_path / "room.ply"],
            up_axis="+z",
        )
    )
    assert (await got(project.scene("room.ply"))).up_axis == "+z"
    cloud = await got(project.scene_points("room.ply"))
    assert len(cloud) == 4000 and cloud.colours is not None
    # The file's own coordinates, in some order; and -y is up once levelled.
    assert np.allclose(cloud.points.min(axis=0), points.min(axis=0), atol=1e-3)
    assert np.allclose(np.ptp(cloud.levelled()[:, 1]), np.ptp(points[:, 2]), atol=1e-3)
    await close(vf)


@both
async def test_a_videos_answers_belong_to_the_video(kind, url, tmp_path):
    import cv2

    from visiofirm.errors import ValidationFailed
    from visiofirm.schema import Number

    clip = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for shade in range(10):
        writer.write(np.full((48, 64, 3), shade * 20, np.uint8))
    writer.release()
    _, key, _ = account("clip", kind)
    vf = kind(url, api_key=key)
    project = await got(
        vf.create_project(
            f"V{kind.__name__}", setup_type="Video Detection", classes=["car"], files=[clip], target_fps=10
        )
    )
    await got(project.fields.add(Number("speed")))
    (video,) = await got(project.videos())
    assert (await got(video.respond(values={"speed": 40}))).values == {"speed": 40}
    await got(video.set_meta({"site": "north"}))
    assert (await got(video.response())).meta == {"site": "north"}
    frames = project.items()
    frame = await anext(aiter(frames)) if kind is AsyncClient else next(iter(frames))
    with pytest.raises(ValidationFailed, match=r"project\.videos"):
        await got(frame.respond(values={"speed": 1}))
    await close(vf)


@both
async def test_a_webhook_takes_a_new_secret(kind, url):
    _, key, _ = account("hook", kind)
    _, stranger, _ = account("nohook", kind)
    vf, other = kind(url, api_key=key), kind(url, api_key=stranger)
    project = await got(vf.create_project(f"H{kind.__name__}", setup_type="Bounding Box", classes=["car"]))
    made = await got(project.webhooks.create("http://127.0.0.1:9/x", events=["images.added"]))
    renewed = await got(project.webhooks.rotate_secret(made.id))
    assert renewed.id == made.id and renewed.secret.startswith("whsec_") and renewed.secret != made.secret
    with pytest.raises(VisioFirmError):
        await got((await got(other.project(project.name))).webhooks.rotate_secret(made.id))
    await close(vf)
    await close(other)


# ------------------------------------------------------------------ small things
def test_a_record_is_true_even_when_it_counts_nothing():
    from visiofirm.schemas import ClassesResult
    from visiofirm.sdk.models import one

    assert one(ClassesResult, {"added": 0, "classes": []})


def test_every_field_builder_takes_its_default_from_the_metadata():
    from visiofirm.schema import Bool, Choice, Count, Date, DateTime, Multi, Number, Rating, Text

    for build in (Bool, Choice, Count, Date, DateTime, Multi, Number, Rating, Text):
        options = {"options": ["a", "b"]} if build in (Choice, Multi) else {}
        assert build("site", default_from="meta.site", **options).default_from == "meta.site"


def test_an_error_body_fits_the_schema_it_is_documented_with(url):
    from visiofirm.schemas import ErrorResponse

    refused = httpx.get(f"{url}/api/v1/projects/nothing-here")
    body = ErrorResponse.model_validate(refused.json())
    assert body.request_id == refused.headers["x-request-id"]
