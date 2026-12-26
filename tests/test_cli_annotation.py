"""The work itself from a terminal, project by project, against a real server."""

from __future__ import annotations

import io
import json

import numpy as np
import pytest
from fake_models import FakeDetector, detect_with, seen
from live_server import serving
from PIL import Image

import visiofirm
from visiofirm.cli import main
from visiofirm.errors import ValidationFailed, VisioFirmError

BOX = {"label": "cat", "bbox": [5, 5, 30, 30]}


def _account(username: str) -> str:
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username

    create_user("Cli", "Work", username, f"{username}@test.local", "work-secret", "acme")
    return generate_api_key(get_user_by_username(username).id)


@pytest.fixture(scope="module")
def server():
    from visiofirm.accounts.user import init_db

    init_db()
    keys = {name: _account(name) for name in ("cliworker", "clistranger")}
    with serving(visiofirm.create_app()) as url:
        yield url, keys


@pytest.fixture
def run(server, tmp_path, monkeypatch, capsys):
    """Run a command and return what it printed; ``code`` is the exit status expected.

    ``out_only`` is what a script reading the command gets: nothing from stderr.
    """
    url, keys = server
    monkeypatch.setenv("VISIOFIRM_URL", url)
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.chdir(tmp_path)

    def call(*argv: str, code: int = 0, who: str = "cliworker", out_only: bool = False) -> str:
        monkeypatch.setenv("VISIOFIRM_API_KEY", keys[who])
        monkeypatch.setattr("sys.stdin", io.StringIO(""))
        capsys.readouterr()
        status = main(list(argv))
        printed = capsys.readouterr()
        assert status == code, printed
        return printed.out if out_only else printed.out + printed.err

    return call


@pytest.fixture
def sdk(server):
    from visiofirm import Client

    url, keys = server
    with Client(url, api_key=keys["cliworker"]) as client:
        yield client


def _photos(folder, count: int = 3):
    folder.mkdir(exist_ok=True)
    rng = np.random.default_rng(1)
    for i in range(count):
        picture = rng.integers(0, 255, (60, 80, 3), dtype=np.uint8)
        Image.fromarray(picture).save(folder / f"w{i}.png")
    return str(folder)


@pytest.fixture
def made(run, tmp_path, request):
    """A project with three images, made by the command itself."""
    name = f"Work{abs(hash(request.node.name)) % 10**8}"
    run("create", name, _photos(tmp_path / "photos"), "--type", "Bounding Box", "--classes", "cat, dog")
    return name


def test_create_takes_a_type_or_a_template(run, sdk, tmp_path) -> None:
    folder = _photos(tmp_path / "in", 2)
    detail = json.loads(
        run("create", "CliMade", folder, "--type", "Bounding Box", "--classes", "a,b", "--json")
    )
    assert detail["classes"] == ["a", "b"] and len(list(sdk.project("CliMade").images())) == 2
    key = sdk.list_templates()[0].key
    assert "Created CliFromKey" in run("create", "CliFromKey", "--template", key)
    assert "--type" in run("create", "CliNeither", code=2)
    assert "--type" in run("create", "CliBoth", "--type", "OCR", "--template", key, code=2)
    made = run("create", "CliText", "--type", "Text Recognition (OCR)", "--ocr-language", "fr")
    assert "Created CliText" in made
    assert sdk.project("CliText").detail().tasks[0].config["language"] == "fr"


def test_uploads_are_staged_read_imported_and_discarded(run, sdk, made, tmp_path) -> None:
    folder = _photos(tmp_path / "more", 1)
    (tmp_path / "more" / "w0.png").rename(tmp_path / "more" / "new.png")
    staged = json.loads(run("uploads", "send", folder, "--json"))["upload_id"]
    assert "new.png" in run("uploads", "status", staged)
    assert "Imported 1 image(s)" in run("uploads", "import", staged, "--project", made)
    other = json.loads(run("uploads", "send", folder, "--json"))["upload_id"]
    assert "Discarded" in run("uploads", "discard", other)
    run("uploads", "status", other, code=1)
    assert "one upload id" in run("uploads", "status", "a", "b", code=2)


def test_what_the_server_refuses_is_named_and_ends_with_1(run, sdk, tmp_path) -> None:
    """`push` said "Pushed 0 of 1", with exit code 0 and no reason."""
    folder = _photos(tmp_path / "some", 1)
    (tmp_path / "some" / "broken.jpg").write_bytes(b"no picture")
    broken = str(tmp_path / "some" / "broken.jpg")
    (tmp_path / "some" / "notes.docx").write_bytes(b"no media")
    named = ("broken.jpg: ", "notes.docx: unsupported file type")

    said = run("create", "Refused", folder, "--type", "Bounding Box", "--classes", "cat", code=1)
    assert "Created Refused" in said and all(line in said for line in named)
    key = sdk.list_templates()[0].key
    answer = json.loads(
        run("create", "RefusedTwo", folder, "--template", key, "--json", code=1, out_only=True)
    )
    assert {one["filename"] for one in answer["rejected"]} == {"broken.jpg", "notes.docx"}

    here = ("--project", "Refused")
    assert "broken.jpg: " in run("push", broken, *here, code=1)
    for n in range(24):
        (tmp_path / "many").mkdir(exist_ok=True)
        (tmp_path / "many" / f"torn{n}.jpg").write_bytes(b"no picture")
    said = run("push", str(tmp_path / "many"), *here, code=1)
    assert said.count(".jpg: ") == 20 and "and 4 more" in said

    assert "notes.docx" in run("uploads", "send", folder, code=1)
    staged = json.loads(run("uploads", "send", folder, "--json", code=1, out_only=True))["upload_id"]
    assert "broken.jpg: " in run("uploads", "import", staged, *here, code=1)
    refused = sdk.project("Refused").import_files([folder]).rejected
    assert {one.filename: one.taken for one in refused} == {
        "broken.jpg": False,
        "notes.docx": False,
        "w0.png": True,
    }


def test_a_file_sent_before_is_no_failure(run, sdk, tmp_path) -> None:
    """ "Push again to send the rest" must not end as a failure for what arrived the first time."""
    here = ("--project", "SentBefore")
    first = _photos(tmp_path / "photos", 1)
    run("create", "SentBefore", first, "--type", "Bounding Box", "--classes", "cat")
    folder = _photos(tmp_path / "photos", 5)
    said = run("push", folder, *here)
    assert "Pushed 4 of 5" in said and "1 already there by name, left as they are: w0.png" in said
    said = run("push", folder, *here)
    assert "Pushed 0 of 5" in said and "5 already there by name" in said and said.count(".png") == 3
    staged = sdk.upload([folder]).upload_id
    assert "5 already there by name" in run("uploads", "import", staged, *here)
    staged = sdk.upload([folder]).upload_id
    answer = json.loads(run("uploads", "import", staged, *here, "--json", out_only=True))
    assert len(answer["rejected"]) == 5 and all(one["taken"] for one in answer["rejected"])
    (tmp_path / "photos" / "broken.jpg").write_bytes(b"no picture")
    said = run("push", folder, *here, code=1)
    assert "broken.jpg: " in said and "5 already there by name" in said


def test_an_unfinished_upload_lists_files_by_name(run, sdk) -> None:
    """Chunks that arrived were called missing, and the file was shown as the id its sender chose."""
    upload = sdk.request("POST", "/uploads")["upload_id"]
    for index in range(2):
        sdk.request(
            "PUT",
            f"/uploads/{upload}/chunks",
            data={"file_id": "abc123", "chunk_index": index, "filename": "ride é.mp4"},
            files=[("chunk", ("ride é.mp4", b"x" * 100))],
        )
    sdk.request(
        "PUT",
        f"/uploads/{upload}/chunks",
        data={"file_id": "unnamed", "chunk_index": 0},
        files=[("chunk", ("blob", b"x"))],
    )
    listed = run("uploads", "status", upload)
    assert "missing" not in listed and "abc123" not in listed
    rows = {line.split("  ")[1].strip(): line for line in listed.splitlines()[1:]}
    assert "2 chunk(s) received" in rows["ride é.mp4"] and "1 chunk(s) received" in rows["unnamed"]
    assert json.loads(run("uploads", "status", upload, "--json"))["pending_names"] == {"abc123": "ride é.mp4"}


def test_json_is_all_a_script_reads(run, sdk, made, monkeypatch) -> None:
    """Every command that takes --json prints JSON and nothing else on stdout, writes included."""
    from visiofirm.services.depth import maps

    here = ("--project", made)

    def answer(*argv: str) -> object:
        return json.loads(run(*argv, "--json", out_only=True))

    flag = answer("flags", "add", "w0.png", "Dark", *here)
    assert flag["reason"] == "Dark"
    assert answer("flags", "resolve", str(flag["id"]), "Fine", *here)["resolution"] == "Fine"
    comment = answer("comments", "add", "w0.png", "Hm", *here)
    assert answer("comments", "resolve", str(comment["id"]), *here)["resolved"] is True
    assert answer("comments", "reopen", str(comment["id"]), *here)["resolved"] is False
    upload = sdk.request("POST", "/uploads")["upload_id"]
    assert answer("uploads", "discard", upload) is None
    template = answer("templates", "--save", "Json template", *here)["key"]
    assert answer("templates", "--delete", template) is None
    done = answer("bulk", "split", "--set", "split=val", "--all", *here)
    assert done["state"] == "completed" and done["kind"] == "bulk"
    monkeypatch.setattr(maps, "estimate_for_image", lambda repo, path, **how: None)
    cubes = f"{made}Json"
    run("create", cubes, "photos", "--type", "3D Bounding Box", "--classes", "box")
    assert answer("depth", "--all", "--project", cubes)["result"]["estimated"] == 3
    # --no-wait prints the id, for `visiofirm jobs` or a script to follow.
    started = run("depth", "--all", "--refresh", "--no-wait", "--project", cubes, out_only=True).strip()
    assert sdk.job(started).wait(timeout=20).state == "completed"


def test_the_sample_project_is_made_once(run, sdk) -> None:
    said = run("sample")
    folder = sdk.sample_project().name
    assert folder.startswith("Sample_project_") and f"{folder} is ready to open" in said
    again = json.loads(run("sample", "--json", out_only=True))
    assert again["name"] == "Sample project"


def test_errors_stay_off_stdout(run, made) -> None:
    assert run("flags", "resolve", "99999", "--project", made, code=1, out_only=True) == ""
    assert "flag_id: 99999" in run("flags", "resolve", "99999", "--project", made, code=1)


def test_everything_at_once_needs_a_yes(run, sdk, made) -> None:
    here = ("--project", made)
    project = sdk.project(made)
    for image in ("w0.png", "w1.png"):
        project.save_predictions(image, [{**BOX, "confidence": 0.9}])
    assert "--yes" in run("discard", *here, code=2)
    assert "2 suggestion(s) would be deleted" in run("discard", *here, "--dry-run")
    assert "Deleted 1" in run("discard", *here, "--images", "w0.png")
    assert "--yes" in run("bulk", "discard_predictions", "--all", *here, code=2)
    assert len(project.annotations("w1.png").predictions) == 1
    run("bulk", "discard_predictions", "--all", "--yes", *here)
    assert project.annotations("w1.png").predictions == []
    assert "Deleted 0" in run("discard", *here, "--yes")


@pytest.mark.parametrize("given", ["images=x", "action=delete", "filter=x", "self=x", "bogus=1"])
def test_bulk_options_are_the_actions_own(run, made, given) -> None:
    told = run(
        "bulk", "tag", "--set", given, "--set", "value=v", "--images", "w0.png", "--project", made, code=2
    )
    assert "--set takes the action's options" in told and "split_evenly" in told


def test_predictions_are_made_ranked_accepted_and_discarded(run, sdk, made, monkeypatch) -> None:
    detect_with(monkeypatch, seen("cat", 0.9), seen("dog", 0.3, (20, 20, 40, 40)))
    here = ("--project", made)
    assert "3 image(s) processed; 6 suggestion(s)" in run("preannotate", *here)
    assert "w0.png" in run("uncertainty", *here, "--order", "margin")
    run_id = sdk.project(made).runs()[0].id
    assert "3 suggestion(s) would be accepted" in run(
        "accept", *here, "--min-confidence", "0.8", "--run-id", run_id, "--dry-run"
    )
    assert "Accepted 1" in run("accept", *here, "--images", "w0.png")
    assert json.loads(run("discard", *here, "--classes", "dog", "--json"))["deleted"] == 3
    assert "2 suggestion(s) would be deleted" in run("discard", *here, "--dry-run")
    run("evaluate", run_id, *here)
    assert (
        run_id in run("evaluations", *here)
        and run("evaluations", *here, "--run-id", "none").strip() == "(none)"
    )
    started = run("preannotate", *here, "--no-wait", out_only=True).strip()
    assert sdk.job(started).wait(timeout=30).kind == "preannotate"
    run("accept", *here, who="clistranger", code=1)
    run("preannotate", *here, who="clistranger", code=1)


class _Fails(FakeDetector):
    """On the pictures after the first ``at``."""

    def __init__(self, at: int) -> None:
        super().__init__(seen("cat", 0.9))
        self.left = at

    def detect(self, *asked):
        self.left -= 1
        if self.left < 0:
            raise ValidationFailed("The picture is odd")
        return super().detect(*asked)


def test_a_command_says_what_a_run_left_out(run, sdk, made, monkeypatch) -> None:
    here = ("preannotate", "--project", made)
    detect_with(monkeypatch, load=lambda name, *, device: _Fails(1))
    told = run(*here)
    assert "1 image(s) processed" in told and "2 of 3 images left out: The picture is odd (2)" in told
    detect_with(monkeypatch, load=lambda name, *, device: _Fails(0))
    told = run(*here, code=1)
    assert "2 of 2 images left out: The picture is odd (2)" in told and "processed" not in told
    with pytest.raises(VisioFirmError, match="2 of 2 images left out"):
        sdk.project(made).preannotate().wait(timeout=30)
    detect_with(monkeypatch, seen("cat", 0.9))
    run(*here)
    assert "0 image(s) processed" in run(*here)


def test_flags_comments_sets_and_comparison(run, sdk, made) -> None:
    here = ("--project", made)
    assert "Flag" in run("flags", "add", "w0.png", "Too dark?", *here)
    flag = json.loads(run("flags", "list", "w0.png", *here, "--json"))[0]
    assert flag["reason"] == "Too dark?"
    assert "Resolved" in run("flags", "resolve", str(flag["id"]), "Fine", *here)
    assert "Too dark?" not in run("flags", *here) and "Fine" in run("flags", *here, "--all")
    assert "needs an id" in run("flags", "resolve", "w0.png", *here, code=2)

    run("comments", "add", "w0.png", "Missed one", "--issue", "missing_object", *here)
    issue = json.loads(run("comments", *here, "--issues", "--json"))[0]
    run("comments", "add", "w0.png", "Where?", "--reply-to", str(issue["id"]), *here)
    assert "resolved" in run("comments", "resolve", str(issue["id"]), *here)
    assert "Missed one" not in run("comments", *here, "--unresolved", "--issues")
    assert "is open" in run("comments", "reopen", str(issue["id"]), *here)
    run("comments", *here, who="clistranger", code=1)

    project = sdk.project(made)
    own = project.start_annotation_set("w0.png")
    project.save_annotation_set(own.id, [BOX], submit=True)
    assert "submitted" in run("sets", "w0.png", *here)
    project.save_predictions("w0.png", [{**BOX, "confidence": 0.9}])
    assert "cat" in run("compare", "w0.png", "--ai", *here)
    assert json.loads(run("compare", "w0.png", "--ai", "--json", *here))["objects"][0]["label"] == "cat"


def test_many_images_at_once_and_time(run, sdk, made, tmp_path) -> None:
    here = ("--project", made)
    run("bulk", "split", "--set", "split=val", "--images", "w0.png", "w1.png", *here)
    assert "Say which images" in run("bulk", "split", "--set", "split=val", *here, code=2)
    (tmp_path / "filter.json").write_text(
        json.dumps({"op": "and", "rules": [{"key": "filename", "op": "contains", "value": "w2"}]})
    )
    assert '"tasks": 1' in run(
        "bulk", "assign", "--filter", "filter.json", "--set", 'to=["cliworker"]', *here
    )
    (tmp_path / "bad.json").write_text("[1]")
    assert "JSON object" in run("bulk", "flag", "--filter", "bad.json", *here, code=2)
    (tmp_path / "none.json").write_text(json.dumps({"key": "status", "op": "in", "value": []}))
    assert '"deleted": 0' in run("bulk", "delete", "--filter", "none.json", "--yes", *here)
    assert "--yes" in run("bulk", "delete", "--images", "w2.png", *here, code=2)
    assert '"deleted": 1' in run("bulk", "delete", "--images", "w2.png", "--yes", *here)
    assert len(list(sdk.project(made).images())) == 2
    assert "40 s recorded on w0.png" in run("log-time", "w0.png", "40", *here)


def test_similar_images_and_depth(run, sdk, made, monkeypatch) -> None:
    from visiofirm.services import similarity
    from visiofirm.services.depth import maps

    class Embedder:
        def images(self, pictures):
            return np.eye(4, dtype=np.float32)[[i % 4 for i in range(len(pictures))]]

        def texts(self, texts):
            return np.ones((len(texts), 4), dtype=np.float32) / 2

    monkeypatch.setattr(similarity, "embedder", Embedder)
    here = ("--project", made)
    assert "Indexed 3 image(s)" in run("similar", "--build", *here)
    assert "w1.png" in run("similar", "w0.png", *here)
    assert "Give an image" in run("similar", *here, code=2)
    assert "moge" in run("depth", "--models", *here)
    assert "Give an image" in run("depth", *here, code=2)
    cubes = f"{made}Cubes"
    run("create", cubes, "photos", "--type", "3D Bounding Box", "--classes", "box")
    monkeypatch.setattr(maps, "estimate_for_image", lambda repo, path, **how: None)
    assert "Depth of 3 image(s)" in run("depth", "--all", "--project", cubes)


def test_the_document_its_versions_and_applying_one(run, made, tmp_path) -> None:
    here = ("--project", made)
    document = json.loads(run("document", *here))
    document["fields"] = [{"key": "weather", "type": "text"}]
    (tmp_path / "project.json").write_text(json.dumps(document))
    assert "dry run" in run("document", "--apply", "project.json", "--dry-run", *here)
    assert "is at version" in run("document", "--apply", "project.json", "--note", "Weather", *here)
    assert "Weather" in run("document", "--versions", *here)
    assert not json.loads(run("document", "--version", "1", *here))["fields"]
    run("document", *here, who="clistranger", code=1)
    assert "Could not read" in run("document", "--apply", "missing.json", *here, code=2)


def test_tasks_are_added_changed_archived_and_removed(run, sdk, made) -> None:
    here = ("--project", made)
    assert "needs --type" in run("tasks", "--add", "scene", *here, code=2)
    run(
        "tasks",
        "--add",
        "scene",
        "--type",
        "classification",
        "--name",
        "Scene",
        "--classes",
        "day,night",
        *here,
    )
    assert "day, night" in run("tasks", *here)
    assert "Say what to change" in run("tasks", "--update", "scene", *here, code=2)
    assert "Moment" in run("tasks", "--update", "scene", "--name", "Moment", "--position", "0", *here)
    assert "archived" in run("tasks", "--update", "scene", "--archive", *here)
    assert "archived" not in run("tasks", "--update", "scene", "--restore", *here)
    assert "Deleted task scene" in run("tasks", "--remove", "scene", *here)
    assert [task.key for task in sdk.project(made).tasks.list()] == ["box"]


def test_templates_are_saved_and_deleted(run, sdk, made, tmp_path) -> None:
    saved = json.loads(run("templates", "--save", "From work", "--project", made, "--json"))
    assert saved["key"] in run("templates")
    (tmp_path / "project.json").write_text(json.dumps(saved["document"]))
    run("templates", "--save", "From a file", "--from-file", "project.json", "--description", "Kept")
    assert "Deleted" in run("templates", "--delete", saved["key"])
    assert saved["key"] not in [template.key for template in sdk.list_templates()]


def test_webhooks_change_and_take_a_new_secret(run, made) -> None:
    here = ("--project", made)
    where = ("--url", "http://127.0.0.1:9/hook")
    hook = json.loads(run("webhooks", "create", *where, "--events", "images.added", "--json", *here))
    number = str(hook["id"])
    changed = run("webhooks", "update", number, "--events", "annotations.saved,issue.*", "--disable", *here)
    assert "annotations.saved, issue.*" in changed and "Off" in changed
    assert "On" in run("webhooks", "update", number, "--enable", *here)
    renewed = json.loads(run("webhooks", "secret", number, "--json", *here))
    assert renewed["secret"].startswith("whsec_") and renewed["secret"] != hook["secret"]
    assert "needs a webhook id" in run("webhooks", "secret", *here, code=2)
    run("webhooks", "secret", number, *here, who="clistranger", code=1)


def test_login_asks_for_the_second_step(server, run, monkeypatch, capsys, tmp_path) -> None:
    import pyotp

    from visiofirm.accounts import twofactor
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.cli import console

    url, _ = server
    _account("clitwostep")
    user_id = get_user_by_username("clitwostep").id
    code = pyotp.TOTP(twofactor.begin(user_id, "clitwostep@test.local").secret)
    recovery = twofactor.confirm(user_id, code.now())
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.delenv("VISIOFIRM_API_KEY", raising=False)
    sign_in = ["login", url, "--username", "clitwostep", "--password-stdin"]
    monkeypatch.setattr("sys.stdin", io.StringIO("work-secret\n"))
    assert main(sign_in) == 1 and "--token" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin", io.StringIO("work-secret\n"))
    monkeypatch.setattr(console, "interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: recovery[0])
    assert main(sign_in) == 0
    assert json.loads((tmp_path / "creds.json").read_text())["servers"][url]["token"].startswith("vfp_")
