"""What stores a depth map asks for write; what rejects suggestions on many images asks for review, on every way."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import JsonValue

import visiofirm
from tests.fake_models import detect_with, seen
from tests.webhooking import png
from visiofirm.accounts import tokens
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import AuthorizationFailed
from visiofirm.inference import depth as models
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services import bulk
from visiofirm.services.click_segment import SEGMENTER, ClickResult
from visiofirm.services.depth import maps
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.preannotate import running

NAMES = ("a.png", "b.png")
RECT = {"x": 2, "y": 2, "width": 20, "height": 20}
CLICK = {"points": [[10, 10]], "labels": [1]}
LOOKING = ("viewer", "reading")
REFUSALS = ("read-only", "scope", "review permission", "Your role does not allow")


@dataclass(frozen=True, slots=True)
class Site:
    client: TestClient
    bearer: Mapping[str, str]
    org_id: int
    owner: int

    def project(self, setup: SetupType) -> ProjectRepository:
        root = project_root(f"Extent{self.org_id}-{setup.name}")
        if root.exists():
            return ProjectRepository.open(root)
        repo = ProjectRepository.create(root, name=root.name, setup_type=setup, org_id=self.org_id)
        repo.classes.add(["car"])
        repo.images_dir.mkdir()
        for name in NAMES:
            (repo.images_dir / name).write_bytes(png())
        repo.images.add([(str(repo.images_dir / name), 32, 32) for name in NAMES])
        return repo

    def ask(
        self, who: str, method: str, path: str, body: object = None, **query: str | list[str]
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.bearer[who]}"}
        return self.client.request(method, f"/api/v1{path}", json=body, params=query, headers=headers)

    def tool(self, who: str, name: str, **arguments: object) -> httpx.Response:
        """A tool answers 200 and says ``isError``: here with the status its refusal has elsewhere."""
        said = self.ask(who, "POST", f"/agent/tools/{name}", {"arguments": arguments}).json()
        text = json.dumps(said)
        refused = said.get("isError") and any(word in text for word in REFUSALS)
        return httpx.Response(403 if refused else 400 if said.get("isError") else 200, text=text)


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    init_db()
    ids = {}
    ours = uuid.uuid4().hex[:6]
    for who in ("extentowner", "extentviewer"):
        name = f"{who}-{ours}"
        create_user(name.title(), "Extent", name, f"{name}@extent.test", "pw-long-enough", "acme")
        found = get_user_by_username(name)
        assert found is not None
        ids[who] = found.id
    store = get_organisation_store()
    org = store.create_organisation(f"Extent {ours}", owner_id=ids["extentowner"])
    store.add_member(org.org_id, ids["extentviewer"], Role.VIEWER)
    owner = ids["extentowner"]
    bearer = {
        "viewer": tokens.create(ids["extentviewer"], "all")[0],
        "reading": tokens.create(owner, "reading", scopes=["read"])[0],
        "annotating": tokens.create(owner, "annotating", scopes=["read", "write"])[0],
        "reviewing": tokens.create(owner, "reviewing", scopes=["read", "write", "review"])[0],
    }
    with TestClient(visiofirm.create_app()) as client:
        yield Site(client, bearer, org.org_id, owner)


# ------------------------------------------------------------------- depth
@pytest.fixture
def lifted(site, monkeypatch) -> ProjectRepository:
    """A 3D project whose first image has a depth map and whose second has none; no model runs."""

    def estimate(picture: np.ndarray, *, model: str, device: str | None) -> models.DepthMap:
        return models.DepthMap(np.full(picture.shape[:2], 5.0, dtype=np.float32), model)

    def click(*_: object, **__: object) -> ClickResult:
        found = np.zeros((32, 32), dtype=bool)
        found[4:28, 4:28] = True
        return ClickResult(found, 0.9, "none")

    monkeypatch.setattr(models, "estimate", estimate)
    monkeypatch.setattr(SEGMENTER, "click", click)
    repo = site.project(SetupType.BOUNDING_BOX_3D)
    images = repo.images.all()
    maps.estimate_for_image(repo, images[0].path)
    maps.depth_path(repo, images[1].image_id).unlink(missing_ok=True)
    return repo


DEPTH: dict[str, Callable[[Site, str, str, str], httpx.Response]] = {
    "estimate": lambda site, who, name, image: site.ask(
        who, "POST", f"/projects/{name}/images/{image}/depth", {}
    ),
    "lift": lambda site, who, name, image: site.ask(
        who, "POST", f"/projects/{name}/images/{image}/box3d", RECT
    ),
    "points": lambda site, who, name, image: site.ask(
        who, "GET", f"/projects/{name}/images/{image}/pointcloud"
    ),
    "the tool": lambda site, who, name, image: site.tool(who, "estimate_depth", project=name, image=image),
    "the tool that lifts": lambda site, who, name, image: site.tool(
        who, "lift_box3d", project=name, image=image, bbox=[2, 2, 20, 20], fit_to_object=False
    ),
    "a click": lambda site, who, name, image: site.ask(
        who, "POST", f"/projects/{name}/images/{image}/segment", {**CLICK, "box3d": True}
    ),
    "the tool that clicks": lambda site, who, name, image: site.tool(
        who, "segment", project=name, image=image, points=CLICK["points"], box3d=True
    ),
}


@pytest.mark.parametrize("way", DEPTH)
@pytest.mark.parametrize("who", LOOKING)
def test_a_depth_map_that_would_be_stored_asks_for_write(site, lifted, way, who):
    there, missing = NAMES
    assert DEPTH[way](site, who, lifted.folder, there).status_code == 200, "looking at what exists"
    assert DEPTH[way](site, who, lifted.folder, missing).status_code == 403
    assert not maps.depth_path(lifted, lifted.images.named(missing).image_id).exists()
    assert DEPTH[way](site, "annotating", lifted.folder, missing).status_code == 200


@pytest.mark.parametrize("who", LOOKING)
@pytest.mark.parametrize("body", [{"refresh": True}, {"model": "another"}])
def test_estimating_it_again_asks_for_write(site, lifted, who, body):
    path = f"/projects/{lifted.folder}/images/{NAMES[0]}/depth"
    assert site.ask(who, "POST", path, body).status_code == 403
    assert site.ask(who, "GET", path).status_code == 200


@pytest.mark.parametrize("who", LOOKING)
def test_a_click_that_names_another_model_asks_for_write(site, lifted, who):
    path = f"/projects/{lifted.folder}/images/{NAMES[0]}"
    before = site.ask(who, "GET", f"{path}/depth").json()
    asked = {**CLICK, "box3d": True, "model": "another"}
    assert site.ask(who, "POST", f"{path}/segment", asked).status_code == 403
    assert site.ask(who, "GET", f"{path}/depth").json() == before


@pytest.mark.parametrize("who", LOOKING)
def test_a_damaged_depth_map_is_not_estimated_again_for_who_may_only_look(site, lifted, who):
    stored = maps.depth_path(lifted, lifted.images.named(NAMES[0]).image_id)
    whole = stored.read_bytes()
    stored.write_bytes(whole[: len(whole) // 2])
    asked = site.ask(who, "POST", f"/projects/{lifted.folder}/images/{NAMES[0]}/depth", {})
    assert asked.status_code == 403
    assert stored.read_bytes() == whole[: len(whole) // 2]


@pytest.mark.parametrize("who", LOOKING)
def test_the_depth_of_a_whole_project_asks_for_write(site, lifted, who):
    path = f"/projects/{lifted.folder}/depth"
    assert site.ask(who, "POST", path, {}).status_code == 403
    assert site.tool(who, "estimate_depth", project=lifted.folder, all_images=True).status_code == 403
    started = site.ask("annotating", "POST", path, {})
    assert started.status_code == 202
    ended = site.ask("annotating", "GET", f"/jobs/{started.json()['id']}", wait="60").json()
    assert ended["state"] == "completed", ended


# ------------------------------------------------------------- suggestions
@pytest.fixture
def suggested(site) -> ProjectRepository:
    """Two images with one suggestion each."""
    repo = site.project(SetupType.BOUNDING_BOX)
    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 9, 9), confidence=0.6)
    for name in NAMES:
        path = f"/projects/{repo.folder}/images/{name}/predictions"
        wire = {"label": box.label, "bbox": [1, 1, 9, 9], "confidence": box.confidence}
        assert site.ask("reviewing", "PUT", path, {"predictions": [wire]}).status_code == 200
    return repo


def _ids(repo: ProjectRepository, names: list[str]) -> list[int]:
    images = {repo.images.named(name).image_id for name in names}
    return [a.annotation_id for a in repo.predictions.matching() if a.image_id in images]


def _until(true: Callable[[], object]) -> None:
    """Some ways are jobs, which would otherwise run on into the next test."""
    deadline = time.monotonic() + 20
    while not true():
        assert time.monotonic() < deadline
        time.sleep(0.01)


REJECT: dict[str, Callable[[Site, str, ProjectRepository, list[str]], httpx.Response]] = {
    "by image": lambda site, who, repo, names: site.ask(
        who, "DELETE", f"/projects/{repo.folder}/predictions", image=names
    ),
    "by id": lambda site, who, repo, names: site.ask(
        who,
        "DELETE",
        f"/projects/{repo.folder}/predictions",
        annotation_id=[str(found) for found in _ids(repo, names)],
    ),
    "in bulk": lambda site, who, repo, names: site.ask(
        who,
        "POST",
        f"/projects/{repo.folder}/images/bulk",
        {"action": "discard_predictions", "images": names},
    ),
    "as annotations": lambda site, who, repo, names: site.ask(
        who, "POST", f"/projects/{repo.folder}/annotations/delete", {"images": names, "kind": "predictions"}
    ),
    "the tool": lambda site, who, repo, names: site.tool(
        who, "discard_predictions", project=repo.folder, images=names, confirm=True
    ),
    "the tool for annotations": lambda site, who, repo, names: site.tool(
        who, "delete_annotations", project=repo.folder, images=names, kind="predictions", confirm=True
    ),
    "the tool in bulk": lambda site, who, repo, names: site.tool(
        who, "bulk_images", project=repo.folder, action="discard_predictions", images=names, confirm=True
    ),
}


@pytest.mark.parametrize("way", REJECT)
def test_rejecting_on_several_images_asks_for_review(site, suggested, way):
    refused = REJECT[way](site, "annotating", suggested, list(NAMES))
    assert refused.status_code == 403, refused.text
    assert len(_ids(suggested, list(NAMES))) == 2
    assert REJECT[way](site, "reviewing", suggested, list(NAMES)).status_code < 300
    _until(lambda: not _ids(suggested, list(NAMES)))


@pytest.mark.parametrize("way", REJECT)
def test_rejecting_on_one_image_is_annotating(site, suggested, way):
    done = REJECT[way](site, "annotating", suggested, [NAMES[0]])
    assert done.status_code < 300, done.text
    _until(lambda: not _ids(suggested, [NAMES[0]]))
    assert REJECT[way](site, "reading", suggested, [NAMES[1]]).status_code == 403


@pytest.mark.parametrize("query", [{}, {"origin": "*"}, {"class": "car"}, {"dry_run": "true"}])
def test_rejecting_in_the_whole_project_asks_for_review(site, suggested, query):
    path = f"/projects/{suggested.folder}/predictions"
    assert site.ask("annotating", "DELETE", path, **query).status_code == 403
    assert site.ask("reviewing", "DELETE", path, **query).status_code == 200


# A model run over named images empties what other models suggested there.
RUN: dict[str, Callable[[Site, str, ProjectRepository, dict[str, object]], httpx.Response]] = {
    "the route": lambda site, who, repo, asked: site.ask(
        who, "POST", f"/projects/{repo.folder}/predictions", asked
    ),
    "the tool": lambda site, who, repo, asked: site.tool(
        who, "run_preannotation", project=repo.folder, **asked
    ),
}
MODELS = {
    SetupType.BOUNDING_BOX: ({}, "model:grounding_dino_tiny"),
    SetupType.OCR: ({"mode": "ocr", "engine": "rapidocr"}, "model:rapidocr"),
    SetupType.SEMANTIC_SEGMENTATION: ({"model": "upernet-convnext-tiny"}, "model:upernet-convnext-tiny"),
}


@pytest.fixture
def started(monkeypatch) -> list[PreannotateRequest]:
    """The runs that began; no model is loaded."""
    began: list[PreannotateRequest] = []

    def run(repo: ProjectRepository, request: PreannotateRequest, handle: JobHandle) -> dict[str, int]:
        began.append(request)
        return {}

    monkeypatch.setattr(running, "run_preannotation", run)
    return began


def _propose(repo: ProjectRepository, origin: str) -> None:
    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 9, 9), confidence=0.6)
    for name in NAMES:
        repo.predictions.put({repo.images.named(name).image_id: [box]}, origin=origin, replace=True)


@pytest.mark.parametrize("way", RUN)
@pytest.mark.parametrize("setup", MODELS)
def test_a_run_that_empties_other_models_suggestions_asks_for_review(site, started, setup, way) -> None:
    repo, (asked, own) = site.project(setup), MODELS[setup]
    _propose(repo, "model:other")
    both = {**asked, "images": list(NAMES)}

    def begins(who: str, what: dict[str, object]) -> None:
        before = len(started)
        done = RUN[way](site, who, repo, what)
        assert done.status_code < 300, done.text
        _until(lambda: len(started) > before)

    refused = RUN[way](site, "annotating", repo, both)
    assert refused.status_code == 403 and "2 images" in refused.text, refused.text
    begins("annotating", {**asked, "images": [NAMES[0]]})
    begins("annotating", asked)  # it only adds
    begins("reviewing", both)
    _propose(repo, own)
    begins("annotating", both)


@pytest.mark.parametrize("origin", ["model:other", "model:grounding_dino_tiny"])
def test_the_run_asks_again_as_it_starts(site, monkeypatch, origin) -> None:
    """Another model may have come first while it waited."""
    repo = site.project(SetupType.BOUNDING_BOX)
    _propose(repo, origin)
    detect_with(monkeypatch, seen("car", 0.9))
    request = PreannotateRequest(images=list(NAMES))
    job = Job(id="again", kind="preannotate", key="again")

    def run(scopes: list[str]) -> dict[str, JsonValue]:
        with acting_as(Actor(user_id=site.owner, scopes=frozenset(scopes))):
            return running.run_preannotation(repo, request, JobHandle(job))

    if origin == "model:other":
        with pytest.raises(AuthorizationFailed, match="2 images"):
            run(["read", "write"])
        assert {a.origin for a in repo.predictions.matching()} == {origin}
        assert run(["read", "write", "review"])["processed"] == 2
    else:
        assert run(["read", "write"])["processed"] == 2


def _right_for(site: Site, repo: ProjectRepository, model: str) -> object:
    """The right that the owner's run of ``model`` over all the images takes."""
    kept: dict[str, object] = {}

    class Jobs:
        def submit(self, *_: object, **how: object) -> None:
            kept.update(how)

    request = PreannotateRequest(mode="custom-model", model=model, images=list(NAMES))
    with acting_as(Actor(user_id=site.owner)):
        running.start_preannotation(Jobs(), repo, request, site.owner)
    return kept["right"]


@pytest.mark.parametrize(
    ("origin", "right"), [("model:other", "review"), ("model:yolo", "review"), ("model:mine.pt", "write")]
)
def test_the_job_of_a_run_keeps_the_right_it_took(site, origin, right) -> None:
    repo = site.project(SetupType.BOUNDING_BOX)
    _propose(repo, origin)
    assert _right_for(site, repo, "mine.pt") == right


@pytest.mark.parametrize(
    ("origin", "right"),
    [
        ("model:rtdetr-v2-r18", "write"),
        ("model:rtdetr-v2-r50", "review"),
        ("model:rtdetr", "review"),  # of before 2.0: which of them it was is not known
    ],
)
def test_each_rtdetr_model_is_an_origin_of_its_own(site, origin, right) -> None:
    repo = site.project(SetupType.BOUNDING_BOX)
    _propose(repo, origin)
    assert _right_for(site, repo, "rtdetr-v2-r18") == right


# What says "all", and takes suggestions along.
ALONG: dict[str, Callable[[Site, str, ProjectRepository, list[str]], httpx.Response]] = {
    "everything on them": lambda site, who, repo, names: _delete_set(site, who, repo, images=names),
    "by id": lambda site, who, repo, names: _delete_set(site, who, repo, annotation_ids=_ids(repo, names)),
    "of an origin": lambda site, who, repo, names: _delete_set(site, who, repo, origin="*", images=names),
    "of a class": lambda site, who, repo, names: _delete_set(site, who, repo, classes=["car"], images=names),
    "a batch of no suggestions": lambda site, who, repo, names: site.ask(
        who, "POST", f"/projects/{repo.folder}/annotations/batch", {"predictions": dict.fromkeys(names, [])}
    ),
    "a batch of no annotations": lambda site, who, repo, names: site.ask(
        who, "POST", f"/projects/{repo.folder}/annotations/batch", {"annotations": dict.fromkeys(names, [])}
    ),
    "the tool, by origin": lambda site, who, repo, names: site.tool(
        who, "delete_annotations", project=repo.folder, images=names, origin="*", confirm=True
    ),
    "the tool that saves": lambda site, who, repo, names: site.tool(
        who, "save_annotations", project=repo.folder, predictions=dict.fromkeys(names, []), confirm=True
    ),
}


def _delete_set(site: Site, who: str, repo: ProjectRepository, **scope: object) -> httpx.Response:
    return site.ask(who, "POST", f"/projects/{repo.folder}/annotations/delete", scope)


@pytest.mark.parametrize("way", ALONG)
def test_taking_suggestions_along_on_several_images_asks_for_review(site, suggested, way):
    refused = ALONG[way](site, "annotating", suggested, list(NAMES))
    assert refused.status_code == 403, refused.text
    assert "2 images" in refused.text and "reviewer" in refused.text
    assert len(_ids(suggested, list(NAMES))) == 2
    done = ALONG[way](site, "annotating", suggested, [NAMES[0]])
    assert done.status_code < 300, done.text
    assert len(_ids(suggested, list(NAMES))) == 1


@pytest.mark.parametrize("way", ALONG)
def test_a_reviewer_takes_suggestions_along(site, suggested, way):
    done = ALONG[way](site, "reviewing", suggested, list(NAMES))
    assert done.status_code < 300, done.text
    assert not _ids(suggested, list(NAMES))


def test_annotating_many_images_at_once_settles_their_suggestions(site, suggested):
    drawn = [{"label": "car", "bbox": [1, 1, 9, 9]}]
    path = f"/projects/{suggested.folder}/annotations/batch"
    done = site.ask("annotating", "POST", path, {"annotations": dict.fromkeys(NAMES, drawn)})
    assert done.status_code == 200, done.text


def test_in_bulk_far_apart_images_count_together(site, suggested, monkeypatch):
    """The job takes its images a batch at a time, and each batch may hold one."""
    monkeypatch.setattr(bulk, "CHUNK", 1)
    everywhere = {"action": "discard_predictions", "filter": {"op": "and", "rules": []}}
    path = f"/projects/{suggested.folder}/images/bulk"
    assert site.ask("annotating", "POST", path, everywhere).status_code == 403
    assert len(_ids(suggested, list(NAMES))) == 2


def test_the_frames_of_one_video_count_as_one_image(site):
    repo = site.project(SetupType.VIDEO_DETECTION)
    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 9, 9), confidence=0.6)
    videos = []
    for name in ("one.mp4", "two.mp4"):
        record = VideoRecord(0, str(repo.root / name), name, 1.0, 5.0, 5, 32, 32)
        videos.append(repo.videos.add(record))
        for number in (0, 1):
            repo.predictions.put({repo.videos.frame_image_id(videos[-1], number): [box]})
    found = [a.annotation_id for a in repo.predictions.matching()]
    assert len(found) == 4
    refused = _delete_set(site, "annotating", repo, annotation_ids=found)
    assert refused.status_code == 403, refused.text
    done = _delete_set(site, "annotating", repo, annotation_ids=found[:2])
    assert done.status_code == 200, done.text
    path = f"/projects/{repo.folder}/annotations"
    assert site.ask("annotating", "DELETE", path, video_id=str(videos[1])).status_code == 200
    assert not repo.predictions.matching()


def test_clearing_only_suggestions_is_rejecting_them(site, suggested):
    path = f"/projects/{suggested.folder}/annotations"
    assert site.ask("annotating", "DELETE", path).status_code == 403
    assert site.ask("annotating", "DELETE", path, dry_run="true").status_code == 403
    assert site.ask("annotating", "DELETE", path, predictions="true").status_code == 403
    assert site.ask("annotating", "DELETE", path, predictions="true", image=NAMES[0]).status_code == 200
    assert site.ask("reviewing", "DELETE", path, predictions="true").status_code == 200
