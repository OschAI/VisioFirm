"""The git-style CLI against a real server: login, clone, status, commit, tag,
log, diff, push, pull at a tag, whoami, logout."""

from __future__ import annotations

import io
import json
import os
import socket

import httpx
import numpy as np
import pytest
from live_server import serving
from PIL import Image


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (100, 140, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def server():
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Cli", "User", "cliuser", "cli@test.local", "cli-secret", "acme")
    key = generate_api_key(get_user_by_username("cliuser").id)
    with serving(visiofirm.create_app()) as url:
        api = httpx.Client(base_url=f"{url}/api/v1", headers={"Authorization": f"Bearer {key}"}, timeout=60)
        api.post(
            "/projects", json={"name": "CliSet", "setup_type": "Bounding Box", "classes": ["cat", "dog"]}
        )
        api.post(
            "/projects/CliSet/images",
            files=[("files", (f"k{i}.png", _png(i), "image/png")) for i in range(3)],
        )
        yield {"url": url, "api": api, "key": key}


@pytest.fixture
def cli(tmp_path, monkeypatch):
    from visiofirm.cli import main

    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.delenv("VISIOFIRM_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)

    def run(*argv: str, stdin: str = "") -> int:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        return main(list(argv))

    return run


def _box(api, image, label, bbox):
    """Label something as the editor does."""
    api.put(
        f"/projects/CliSet/images/{image}/annotations", json={"annotations": [{"label": label, "bbox": bbox}]}
    ).raise_for_status()


def _class_of_k0(clone):
    """The class number in the label file of k0.png."""
    [text] = [p.read_text() for p in clone.rglob("k0*.txt") if "labels" in p.parts]
    return text.split()[0]


def _status_tells_of_the_commits_of_others(cli, api, capsys) -> None:
    """One's own commit is no news; somebody else's is, also when one's own came after it."""

    def status() -> str:
        capsys.readouterr()
        assert cli("status") == 0
        said = capsys.readouterr()
        return said.out + said.err

    assert "visiofirm pull" not in status()
    assert cli("commit", "--allow-empty", "-m", "mine") == 0
    assert "visiofirm pull" not in status()
    made = api.post("/projects/CliSet/versions/commits", json={"message": "theirs", "allow_empty": True})
    assert made.status_code < 300, made.text
    assert "visiofirm pull" in status()
    assert cli("commit", "--allow-empty", "-m", "mine again") == 0
    assert "visiofirm pull" in status()


def test_git_style_workflow(server, cli, tmp_path, capsys):
    api = server["api"]
    # Sign in with a password: the CLI makes itself a token, stored 0600.
    assert cli("login", server["url"], "--username", "cliuser", "--password-stdin", stdin="wrong\n") == 1
    assert cli("login", server["url"], "--username", "cliuser", "--password-stdin", stdin="cli-secret\n") == 0
    creds = json.loads((tmp_path / "creds.json").read_text())
    entry = creds["servers"][server["url"]]
    assert entry["token"].startswith("vfp_")
    if os.name != "nt":  # Windows has no permission bits for group and others
        assert (tmp_path / "creds.json").stat().st_mode & 0o777 == 0o600
    assert cli("whoami") == 0 and "cliuser" in capsys.readouterr().out

    # Label something, commit it, tag it.
    _box(api, "k0.png", "cat", [5, 5, 30, 30])
    assert cli("commit", "--project", "CliSet", "-m", "first labels") == 0
    assert "first labels" in capsys.readouterr().out
    assert cli("tag", "--project", "CliSet", "v1") == 0
    # Change it after the tag.
    _box(api, "k0.png", "dog", [5, 5, 30, 30])
    _box(api, "k1.png", "cat", [1, 1, 20, 20])

    # Clone at the tag: the dataset as it was.
    assert cli("clone", "CliSet", "ds", "--ref", "v1", "--format", "YOLO") == 0
    clone = tmp_path / "ds"
    config = json.loads((clone / ".visiofirm" / "config.json").read_text())
    assert config["ref"] == "v1" and config["project"] == "CliSet"
    assert _class_of_k0(clone) == "0"  # cat, as tagged; the live label is dog

    # Inside the clone the project is implied.
    os.chdir(clone)
    capsys.readouterr()
    assert cli("status") == 0
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert "image(s) changed since the last commit" in out and "1 tag(s)" in out
    assert cli("diff", "v1") == 0
    out = capsys.readouterr().out
    assert "relabeled" in out and "cat → dog" in out and "added" in out
    assert cli("commit", "-m", "second labels") == 0
    assert cli("log") == 0
    out = capsys.readouterr().out
    assert "second labels" in out and "first labels" in out and "(v1)" in out
    assert cli("tag") == 0 and "v1" in capsys.readouterr().out

    # Pull the live version: the label changed.
    assert cli("pull", "--ref", "main") == 0
    assert _class_of_k0(clone) == "1"

    _status_tells_of_the_commits_of_others(cli, api, capsys)

    # Push new images.
    newdir = tmp_path / "new"
    newdir.mkdir()
    for i in range(2):
        (newdir / f"n{i}.png").write_bytes(_png(100 + i))
    assert cli("push", str(newdir)) == 0
    assert "Pushed 2" in capsys.readouterr().out
    assert len(api.get("/projects/CliSet/images").json()) == 5

    # Deleting a tag, then signing out revokes the token.
    assert cli("tag", "-d", "v1") == 0
    token = entry["token"]
    assert cli("logout") == 0
    assert (
        httpx.get(f"{server['url']}/api/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code
        == 401
    )
    assert cli("whoami") == 1  # not signed in any more


def test_login_with_token_and_errors(server, cli, capsys):
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    raw, _ = tokens.create(get_user_by_username("cliuser").id, "script")
    assert cli("login", server["url"], "--token", raw) == 0
    assert cli("log", "--project", "NoSuchProject") == 1
    assert "not found" in capsys.readouterr().err.lower()
    assert cli("pull") == 2  # not in a clone
    # Logging out of a --token login leaves the user's token alone.
    assert cli("logout") == 0
    assert (
        httpx.get(f"{server['url']}/api/v1/me", headers={"Authorization": f"Bearer {raw}"}).status_code == 200
    )


def test_assign_and_queue(server, cli, capsys):
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    raw, _ = tokens.create(get_user_by_username("cliuser").id, "queue")
    assert cli("login", server["url"], "--token", raw) == 0
    assert cli("assign", "--project", "CliSet", "k2.png", "--to", "cliuser") == 0
    assert "1 image(s) assigned to annotate" in capsys.readouterr().out
    assert cli("queue", "--project", "CliSet") == 0
    assert "1 assigned to you" in capsys.readouterr().out
    assert cli("queue", "--project", "CliSet", "--next") == 0
    assert "k2.png" in capsys.readouterr().out
    assert cli("assign", "--project", "CliSet", "k2.png") == 0
    assert "back in the pool" in capsys.readouterr().out
    assert cli("assign", "--project", "CliSet", "nope.png", "--to", "cliuser") == 1


def test_sdk_account_tokens_and_bulk_changes(server):
    """The Python SDK: account, tokens, sessions, scoped pre-annotation inputs,
    bulk delete, relabel, accept and discard, each with its dry run."""
    from visiofirm import Client
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.errors import ValidationFailed

    user_id = get_user_by_username("cliuser").id
    raw, token = tokens.create(user_id, "sdk")
    vf = Client(server["url"], api_key=raw)
    assert vf.me().username == "cliuser"
    assert any(t.name == "sdk" and t.last_used_at for t in vf.tokens())
    httpx.post(f"{server['url']}/auth/login", data={"identifier": "cliuser", "password": "cli-secret"})
    assert any(s.method == "password" for s in vf.sessions())

    vf.create_project("SdkSet", setup_type="Bounding Box", classes=["van", "car", "person"])
    project = vf.project("SdkSet")
    server["api"].post(
        "/projects/SdkSet/images",
        files=[("files", (f"s{i}.png", _png(10 + i), "image/png")) for i in range(2)],
    )
    box = {"type": "rect", "x": 5, "y": 5, "width": 20, "height": 20}
    for name in ("s0.png", "s1.png"):
        server["api"].put(
            f"/projects/SdkSet/images/{name}/predictions",
            json={
                "predictions": [
                    {**box, "label": "van", "confidence": 0.9},
                    {**box, "label": "person", "confidence": 0.3},
                ]
            },
        )
    assert project.relabel("car", classes=["van"], dry_run=True).would_change == 2
    assert project.relabel("car", classes=["van"], kind="predictions").changed == 2
    assert project.discard_predictions(classes=["person"], dry_run=True).deleted == 0
    assert project.discard_predictions(classes=["person"]).deleted == 2
    accepted = project.accept_predictions(classes=["car"], images=["s0.png"], min_confidence=0.5)
    assert accepted.accepted == 1
    gone = project.delete_annotations(images=["s0.png"], classes=["car"], kind="annotations")
    assert gone.changed == 1
    with pytest.raises(ValidationFailed):
        project.relabel("bicycle")  # not a class of the project

    assert vf.revoke_token(token.id).revoked is True
    with pytest.raises(Exception, match="credentials"):
        vf.me()


def test_admin_account_commands(server, capsys):
    """Operators reset a password (signing the account out), end sessions and
    switch off two-step sign-in for someone who lost their authenticator."""
    import pyotp

    from visiofirm.accounts import sessions, twofactor
    from visiofirm.accounts.user import create_user, get_user_by_username
    from visiofirm.cli import main

    create_user("Lost", "Phone", "lostphone", "lost@test.local", "old-secret", "acme")
    user_id = get_user_by_username("lostphone").id
    browser = httpx.Client(base_url=server["url"])
    browser.post("/auth/login", data={"identifier": "lostphone", "password": "old-secret"})
    assert len(sessions.of_user(user_id)) == 1
    enrolment = twofactor.begin(user_id, "lost@test.local")
    twofactor.confirm(user_id, pyotp.TOTP(enrolment.secret).now())

    assert main(["users", "list"]) == 0
    listed = capsys.readouterr().out
    assert "lostphone" in listed and "on" in listed
    assert main(["users", "reset-2fa", "lostphone"]) == 0
    assert not twofactor.status(user_id).enabled
    assert main(["users", "sign-out", "lost@test.local"]) == 0
    assert "1 sessions" in capsys.readouterr().out
    assert browser.get("/api/v1/me").status_code == 401
    browser.post("/auth/login", data={"identifier": "lostphone", "password": "old-secret"})
    assert main(["users", "passwd", "lostphone", "--password", "new-secret-1"]) == 0
    assert browser.get("/api/v1/me").status_code == 401  # signed out by the reset
    assert main(["users", "reset-2fa", "nobody"]) == 1

    from visiofirm.db import audit

    via = {(e.action, e.channel) for e in audit.entries(search="lostphone")}
    assert {("user.reset_two_factor", "cli"), ("user.sign_out_everywhere", "cli")} <= via


def test_sdk_downloads_an_export(server):
    """Binary replies come back as bytes: the export archive, not a JSON decode error."""
    import zipfile

    from visiofirm import Client
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    server["api"].put(
        "/projects/CliSet/images/k2.png/annotations",
        json={"annotations": [{"label": "dog", "bbox": [2, 2, 20, 20]}]},
    )
    raw, _ = tokens.create(get_user_by_username("cliuser").id, "export")
    archive = Client(server["url"], api_key=raw).project("CliSet").export(format="YOLO", images=["k2.png"])
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        names = zipped.namelist()
    assert any(name.endswith("k2.png") for name in names)
    assert not any("k1" in name for name in names)


def test_ocr_cli_reads_searches_and_preannotates(server, cli, monkeypatch, capsys):
    from fake_models import FakeReader, read_with

    from visiofirm.inference.ocr.reading import TextBox

    class FakeOcr(FakeReader):
        def read(self, image, *, languages, granularity):
            return [
                TextBox("60606", 0.95, (2.0, 2.0, 40.0, 12.0), (2.0, 2.0, 42.0, 2.0, 42.0, 14.0, 2.0, 14.0))
            ]

    read_with(monkeypatch, FakeOcr())
    api = server["api"]
    made = api.post(
        "/projects", json={"name": "CliOcr", "setup_type": "Text Recognition (OCR)", "classes": []}
    )
    assert made.status_code == 201, made.text
    api.post("/projects/CliOcr/images", files=[("files", ("o0.png", _png(3), "image/png"))])
    monkeypatch.setenv("VISIOFIRM_URL", server["url"])
    monkeypatch.setenv("VISIOFIRM_API_KEY", server["key"])
    capsys.readouterr()
    assert cli("ocr", "--project", "CliOcr", "o0.png", "--json") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["text"] == "60606" and out["engine"] == "rapidocr"
    assert cli("ocr", "--project", "CliOcr", "--preannotate") == 0
    assert "1 text region" in capsys.readouterr().out
    assert cli("ocr", "--project", "CliOcr", "--search", "60606") == 0
    assert "o0.png" in capsys.readouterr().out


def test_unreachable_server_is_an_error_not_a_traceback(cli, monkeypatch, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # free, so nothing answers
    monkeypatch.setenv("VISIOFIRM_TOKEN", "vfp_unused")
    assert cli("whoami", "--server", f"http://127.0.0.1:{port}") == 1
    assert "Cannot reach" in capsys.readouterr().err


def test_schema_command_reads_and_sets_class_schema(server, cli, tmp_path, capsys):
    raw = server["api"].headers["Authorization"].split()[1]
    assert cli("login", server["url"], "--token", raw) == 0
    capsys.readouterr()
    assert cli("schema", "cat", "--project", "CliSet") == 0
    assert "No attributes" in capsys.readouterr().out
    schema_file = tmp_path / "schema.json"
    schema_file.write_text(
        json.dumps({"attributes": [{"key": "note", "type": "text", "required": False}]}), encoding="utf-8"
    )
    assert cli("schema", "cat", "--project", "CliSet", "--set", str(schema_file)) == 0
    out = capsys.readouterr().out
    assert "note" in out and "text" in out
    assert cli("schema", "cat", "--project", "CliSet", "--json") == 0
    assert '"key": "note"' in capsys.readouterr().out
    assert cli("schema", "cat", "--project", "CliSet", "--if-match", "1") != 0  # nothing to compare it for
    assert "--set" in capsys.readouterr().err


def test_fields_columns_templates_and_response_commands(server, cli, tmp_path, capsys):
    raw = server["api"].headers["Authorization"].split()[1]
    assert cli("login", server["url"], "--token", raw) == 0
    capsys.readouterr()
    assert cli("templates", "--json") == 0
    templates = json.loads(capsys.readouterr().out)
    assert any(row["key"] == "count_video_events" for row in templates)
    assert cli("templates", "--show", "driving_scenes") == 0
    assert "Driving scenes" in capsys.readouterr().out

    field_file = tmp_path / "field.json"
    field_file.write_text(json.dumps({"key": "notes", "type": "text"}), encoding="utf-8")
    assert cli("fields", "--project", "CliSet", "--add", str(field_file)) == 0
    capsys.readouterr()
    assert cli("fields", "--project", "CliSet", "--json") == 0
    fields = json.loads(capsys.readouterr().out)
    assert any(item["key"] == "notes" for item in fields)

    column_file = tmp_path / "column.json"
    column_file.write_text(
        json.dumps({"name": "Notes", "source": {"type": "field", "field": "notes"}}), encoding="utf-8"
    )
    assert cli("columns", "--project", "CliSet", "--add", str(column_file)) == 0
    capsys.readouterr()
    assert cli("columns", "--project", "CliSet", "--json") == 0
    columns = json.loads(capsys.readouterr().out)
    assert any(item["key"] == "notes" for item in columns)

    image_id = server["api"].get("/projects/CliSet/images").json()[0]["id"]
    response_file = tmp_path / "response.json"
    response_file.write_text(json.dumps({"values": {"notes": "from cli"}}), encoding="utf-8")
    assert cli("response", str(image_id), "--project", "CliSet", "--write", str(response_file)) == 0
    written = json.loads(capsys.readouterr().out)
    assert written["values"]["notes"] == "from cli"
    assert cli("response", str(image_id), "--project", "CliSet", "--json") == 0
    assert json.loads(capsys.readouterr().out)["values"]["notes"] == "from cli"
    assert cli("columns", "--project", "CliSet", "--remove", "notes") == 0
    capsys.readouterr()
    assert cli("fields", "--project", "CliSet", "--remove", "notes", "--confirm") == 0
