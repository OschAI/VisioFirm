"""What jobs can use is what the workers have: they say so in the queue, and the server answers from it."""

from __future__ import annotations

import json
import uuid

import pytest
import queueing
from fastapi.testclient import TestClient

import visiofirm
from tests.webhooking import png
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.agent.tools.base import ToolContext
from visiofirm.agent.tools.meta import get_server_info
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import AuthorizationFailed
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services import abilities
from visiofirm.services.preannotate import running
from visiofirm.services.queue import QueueJobs, QueueUnavailable
from visiofirm.services.worker_roster import WORKER_KEY, WORKERS_KEY, Abilities

queue = queueing.queue
YOLO = "yolo26n.pt"


def able(
    *, detect: tuple[str, ...] = ("rtdetr-v2-r18", YOLO), ocr: tuple[str, ...] = (), gpu=None, scenes=()
):
    """A worker with these models: what this process would say, with its packages replaced."""
    own = abilities.of_this_process()
    engines = [
        one.model_copy(
            update={"available": one.name in ocr, "missing": [] if one.name in ocr else [one.name]}
        )
        for one in own.models.ocr
    ]
    models = own.models.model_copy(
        update={
            "detectors": {"detect": list(detect), "pose": []},
            "open_vocabulary": ["tiny", "base"],
            "ocr": engines,
            "device": f"{gpu or 'cpu'}/float32",
        }
    )
    devices = own.devices.model_copy(
        update={
            "device": models.device,
            "gpu": gpu,
            "cuda_available": gpu == "cuda",
            "inference_installed": True,
        }
    )
    return Abilities(models=models, devices=devices, scenes_missing=list(scenes))


@pytest.fixture
def worker():
    """Starts workers that say what they can run, and ends them."""
    started = []

    def start(said: Abilities, pool: str = "default") -> QueueJobs:
        one = QueueJobs(queueing.REDIS_URL, beat_seconds=queueing.NEVER)
        started.append(one)
        one.announce(said, pool)
        return one

    yield start
    for one in started:
        one.shutdown()


@pytest.fixture
def client(queue, cache_dir):
    init_db()
    create_user("W", "A", "abilities", "abilities@t.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("abilities").id)
    app = visiofirm.create_app()
    headers = {"Authorization": f"Bearer {key}"}
    with TestClient(app, base_url="http://testserver/api/v1", headers=headers) as made:
        own, app.state.jobs = app.state.jobs, queue
        yield made
        app.state.jobs = own


def test_without_a_queue_a_job_can_use_what_this_process_has() -> None:
    from visiofirm.services import server_info
    from visiofirm.services.local_jobs import InProcessJobs

    jobs = InProcessJobs()
    try:
        assert abilities.models(jobs) == server_info.models() and server_info.models().workers is None
        assert abilities.devices(jobs) == server_info.devices()
    finally:
        jobs.shutdown()


def test_the_server_names_the_models_of_its_worker(client, worker) -> None:
    """The dialog said "None installed" beside a worker that had them all, and offered no GPU."""
    worker(able(ocr=("rapidocr",), gpu="cuda"))
    models = client.get("/models").json()
    assert models["detectors"]["detect"] == ["rtdetr-v2-r18", YOLO] and models["workers"] == 1
    assert [one["name"] for one in models["ocr"] if one["available"]] == ["rapidocr"]
    devices = client.get("/devices").json()
    assert (devices["gpu"], devices["cuda_available"], devices["workers"]) == ("cuda", True, 1)
    # A click and one image's detection are the server's own.
    assert client.get("/models", params={"on": "server"}).json() == abilities.models(None).model_dump(
        mode="json"
    )
    assert client.get("/devices", params={"on": "server"}).json()["workers"] is None


def test_a_job_may_land_on_any_worker_so_all_must_have_the_model(queue, worker) -> None:
    worker(able(ocr=("rapidocr", "doctr"), gpu="cuda"))
    second = worker(able(detect=("rtdetr-v2-r18",), ocr=("doctr",)))
    worker(able(detect=()), pool="other")  # none of these jobs goes there
    both = abilities.models(queue)
    assert both.detectors["detect"] == ["rtdetr-v2-r18"] and both.workers == 2
    assert {one.name: one.missing for one in both.ocr if not one.available} == {
        "rapidocr": ["rapidocr"],
        "tesseract": ["tesseract"],
    }
    assert sorted(both.device.split(", ")) == ["cpu/float32", "cuda/float32"]
    assert abilities.devices(queue).gpu is None
    second.shutdown()
    assert abilities.models(queue).detectors["detect"] == ["rtdetr-v2-r18", YOLO]
    assert abilities.devices(queue).gpu == "cuda"


def test_while_no_worker_is_there_that_is_what_it_says(client) -> None:
    models = client.get("/models").json()
    assert models["workers"] == 0 and models["device"] == "no worker is running"
    assert not any(models["detectors"].values()) and models["open_vocabulary"] == []
    assert not any(one["available"] or one["missing"] for one in [*models["segmenters"], *models["ocr"]])
    devices = client.get("/devices").json()
    assert (devices["device"], devices["gpu"], devices["workers"]) == ("no worker is running", None, 0)


def test_a_worker_that_ended_without_a_word_is_forgotten(queue, worker) -> None:
    one = worker(able())
    [name] = queue._redis.keys(f"{WORKER_KEY}:*")
    assert 0 < queue._redis.pttl(name) <= 6 * queueing.NEVER * 1000
    queue._redis.delete(name)  # it expired, or Redis was emptied
    assert abilities.models(queue).workers == 0 and not queue._redis.exists(WORKERS_KEY)
    one._look_after()
    assert abilities.models(queue).workers == 1


def test_a_worker_of_another_version_is_left_out(queue, worker, caplog) -> None:
    worker(able())
    queue._redis.set(f"{WORKER_KEY}:other", "{}")
    queue._redis.sadd(WORKERS_KEY, f"{WORKER_KEY}:other")
    assert abilities.models(queue).workers == 1
    assert "A worker of another version is left out" in caplog.text


def test_the_assistant_tells_the_models_of_jobs_from_those_of_the_server(queue, worker) -> None:
    init_db()
    create_user("W", "B", "abilitiesagent", "abilitiesagent@t.local", "pw", "acme")
    worker(able(detect=("rtdetr-v2-r18",)))
    ctx = ToolContext(user=get_user_by_username("abilitiesagent"), jobs=queue)
    told = get_server_info(ctx, {}).data
    assert told["models"]["detectors"]["detect"] == ["rtdetr-v2-r18"]
    assert told["without_a_job"]["models"]["workers"] is None


def test_a_scene_needs_what_the_workers_lack_not_the_server(client, queue, worker, monkeypatch) -> None:
    """A platform without the scenes extra refused scenes that its worker could convert."""
    monkeypatch.setattr("visiofirm.services.abilities.missing_modules", lambda: ["laspy"])
    body = {"name": "WorkerScenes", "setup_type": "3D Scene", "classes": ["car"]}
    lacking = worker(able(scenes=["trimesh"]))
    refused = client.post("/projects", json=body)
    assert refused.status_code == 400 and refused.json()["context"]["missing"] == ["trimesh"], refused.text
    lacking.shutdown()
    worker(able())
    made = client.post("/projects", json=body)
    assert made.status_code == 201, made.text


@pytest.fixture
def read_twice(client):
    """A project of two pictures, and its owner, for a token that may not review. Give the engine that read both."""
    from visiofirm.accounts.access import project_root
    from visiofirm.db.organisations import get_organisation_store

    owner = get_user_by_username("abilities")
    org = get_organisation_store().create_organisation(f"Reads {uuid.uuid4().hex[:6]}", owner_id=owner.id)
    root = project_root(f"Reads-{uuid.uuid4().hex[:6]}")
    repo = ProjectRepository.create(root, name=root.name, setup_type=SetupType.OCR, org_id=org.org_id)
    repo.images_dir.mkdir()
    for name in ("a.png", "b.png"):
        (repo.images_dir / name).write_bytes(png())
    repo.images.add([(str(repo.images_dir / name), 32, 32) for name in ("a.png", "b.png")])

    def by(engine: str) -> tuple[ProjectRepository, int]:
        line = Annotation("text", AnnotationKind.RECT, box=BBox(1, 1, 9, 9), text="hi", confidence=0.9)
        found = {image.image_id: [line] for image in repo.images.all()}
        repo.predictions.put(found, origin=f"model:{engine}", replace=True)
        return repo, owner.id

    return by


def _start(queue: QueueJobs, repo: ProjectRepository, person: int) -> dict:
    """What a run over both pictures asks of the worker that takes it."""
    request = PreannotateRequest(mode="ocr", images=["a.png", "b.png"])
    with acting_as(Actor(user_id=person, scopes=frozenset({"read", "write"}))):
        job = running.start_preannotation(queue, repo, request, person)
    return json.loads(queue._redis.hget(f"visiofirm:job:{job.id}", "payload"))["request"]


def test_a_worker_reads_with_the_engine_that_the_right_was_checked_for(queue, worker, read_twice) -> None:
    """Each worker chose again by its own packages, and could turn another engine's suggestions down."""
    worker(able(ocr=("rapidocr", "tesseract")))
    worker(able(ocr=("tesseract",)))
    assert _start(queue, *read_twice("tesseract"))["engine"] == "tesseract"


@pytest.mark.parametrize("there", [("rapidocr", "tesseract"), ("doctr",), None])
def test_another_engines_suggestions_need_the_right_to_review(queue, worker, read_twice, there) -> None:
    """Without a worker, or with none in common, the engine is not known: any may be another."""
    if there:
        worker(able(ocr=there))
        worker(able(ocr=("tesseract",)))
    with pytest.raises(AuthorizationFailed, match="needs the review permission"):
        _start(queue, *read_twice("rapidocr"))


def test_a_queue_that_does_not_answer_takes_no_weaker_right(queue, read_twice, monkeypatch) -> None:
    def cut(_pool: str) -> list[Abilities]:
        raise queue._errors("cut")

    monkeypatch.setattr(queue._roster, "of", cut)
    with pytest.raises(QueueUnavailable):
        _start(queue, *read_twice("rapidocr"))
