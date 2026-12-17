"""Semantic Segmentation projects: label maps as RLE masks, label PNGs, the
HTTP API, review, pre-annotation, import and export.

Every image and label map is drawn here: a 40x30 picture with a "sky" band
on top and a "road" band below, so the masks they should give are known.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image
from png_headers import claimed_png
from sqlalchemy import func, select

from visiofirm.annotypes import get_type
from visiofirm.db.engine import connection
from visiofirm.db.tables import annotation_blob
from visiofirm.domain import Annotation, AnnotationKind, BBox, Mask, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.services import semantic, versioning

WIDTH, HEIGHT = 40, 30
CLASSES = ["sky", "road", "car"]


def _label_map() -> np.ndarray:
    """Index 1 (sky) on the top ten rows, 2 (road) on the bottom ten, nothing between."""
    label_map = np.zeros((HEIGHT, WIDTH), dtype=np.uint8)
    label_map[:10] = 1
    label_map[20:] = 2
    return label_map


def _png(array: np.ndarray, mode: str) -> bytes:
    picture = Image.fromarray(array, mode=mode)
    if mode == "P":
        picture.putpalette(semantic.palette())
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


def _picture() -> bytes:
    rng = np.random.default_rng(0)
    return _png(rng.integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8), "RGB")


# ------------------------------------------------------------------ masks
@pytest.mark.parametrize("seed", range(20))
def test_rle_round_trips_any_shape(seed) -> None:
    rng = np.random.default_rng(seed)
    height, width = rng.integers(1, 25, 2)
    pixels = rng.random((height, width)) < rng.random()
    mask = semantic.encode(pixels)
    assert np.array_equal(semantic.decode(mask), pixels)
    assert mask.area == int(pixels.sum()) and sum(mask.counts) == height * width


def test_rle_is_coco_column_major_and_starts_unlabelled() -> None:
    pixels = np.array([[1, 0], [1, 1]], dtype=bool)
    # Columns first: (1, 1) then (0, 1); a leading 0 says the first run is labelled.
    assert semantic.encode(pixels).as_values() == {"size": [2, 2], "counts": [0, 2, 1, 1]}


def test_a_mask_whose_runs_miss_pixels_is_refused() -> None:
    with pytest.raises(ValidationFailed):
        Mask(2, 2, (1, 2))
    with pytest.raises(ValidationFailed):
        Annotation(label="sky", kind=AnnotationKind.MASK, box=BBox(0, 0, 1, 1))


def test_overlapping_masks_settle_to_the_first_and_predictions_fill_only_gaps() -> None:
    top = np.zeros((HEIGHT, WIDTH), dtype=bool)
    top[:15] = True
    everything = np.ones((HEIGHT, WIDTH), dtype=bool)
    sky = Annotation(
        label="sky", kind=AnnotationKind.MASK, box=BBox(0, 0, WIDTH, 15), mask=semantic.encode(top)
    )
    road = replace(sky, label="road", mask=semantic.encode(everything))
    guess = replace(sky, label="car", mask=semantic.encode(everything), confidence=0.9)
    label_map, labels = semantic.compose([sky, road, guess], HEIGHT, WIDTH)
    assert labels[:2] == ["sky", "road"] and (label_map[:15] == 1).all() and (label_map[15:] == 2).all()
    settled = semantic.disjoint([sky, road, guess], HEIGHT, WIDTH)
    assert semantic.coverage(settled) == {"sky": 15 * WIDTH, "road": 15 * WIDTH}
    assert settled[-1] is guess


def test_a_mask_of_another_size_is_refused() -> None:
    small = semantic.encode(np.ones((2, 2), dtype=bool))
    item = Annotation(label="sky", kind=AnnotationKind.MASK, box=BBox(0, 0, 2, 2), mask=small)
    with pytest.raises(ValidationFailed):
        semantic.disjoint([item], HEIGHT, WIDTH)


# ------------------------------------------------------------------ label PNGs
@pytest.mark.parametrize("mode", ["P", "L"])
def test_label_pngs_round_trip(mode) -> None:
    masks = semantic.from_png(_png(_label_map(), mode), CLASSES, HEIGHT, WIDTH)
    assert [m.label for m in masks] == ["sky", "road"]
    assert masks[0].box == BBox(0, 0, WIDTH, 10)
    written = Image.open(io.BytesIO(semantic.to_png(masks, CLASSES, HEIGHT, WIDTH)))
    assert written.mode == "P" and np.array_equal(np.asarray(written), _label_map())
    # Pascal VOC's palette: index 1 is dark red.
    assert written.getpalette()[3:6] == [128, 0, 0]


def test_void_is_unlabelled_and_unknown_indices_are_refused() -> None:
    label_map = _label_map()
    label_map[10:20] = semantic.VOID
    assert semantic.coverage(semantic.from_png(_png(label_map, "P"), CLASSES, HEIGHT, WIDTH)) == {
        "sky": 10 * WIDTH,
        "road": 10 * WIDTH,
    }
    label_map[0, 0] = 9
    with pytest.raises(ValidationFailed):
        semantic.from_png(_png(label_map, "P"), CLASSES, HEIGHT, WIDTH)
    with pytest.raises(ValidationFailed):
        semantic.from_png(_png(np.zeros((HEIGHT, WIDTH, 3), np.uint8), "RGB"), CLASSES, HEIGHT, WIDTH)
    with pytest.raises(ValidationFailed):
        semantic.from_png(_png(_label_map()[:5], "P"), CLASSES, HEIGHT, WIDTH)


# ------------------------------------------------------------------ model output
def test_instances_paint_the_surer_object_on_top() -> None:
    left = np.zeros((HEIGHT, WIDTH), dtype=bool)
    left[:, :25] = True
    right = np.zeros((HEIGHT, WIDTH), dtype=bool)
    right[:, 15:] = True
    found = semantic.from_instances([left, right, right], ["car", "road", "road"], [0.4, 0.8, 0.6])
    by_label = {a.label: a for a in found}
    assert by_label["road"].mask.area == 25 * HEIGHT and by_label["road"].confidence == 0.8
    assert by_label["car"].mask.area == 15 * HEIGHT and all(a.is_prediction for a in found)


def test_a_semantic_models_classes_are_named_as_the_project_names_them() -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.inference.semantic import ClassMap
    from visiofirm.services.detect import prompting
    from visiofirm.services.preannotate import from_class_map

    class_map = np.asarray(_label_map(), dtype=np.int32)
    names = {0: "wall", 1: "sky", 2: "road;route"}
    found = from_class_map(
        ClassMap(class_map, names, {0: 0.5, 1: 0.9, 2: 0.7}),
        prompting(CLASSES, prompt_map={"road": "route"}),
    )
    assert {a.label: a.confidence for a in found} == {"sky": 0.9, "road": 0.7}


def test_the_catalogue_offers_semantic_weights_only_for_semantic_projects() -> None:
    from visiofirm.inference.registry import ultralytics_installed
    from visiofirm.utils.downloader import catalogue

    if not ultralytics_installed():
        pytest.skip("needs the ultralytics extra")
    semantic_weights = catalogue("semantic")
    assert semantic_weights and all("-sem" in name for name in semantic_weights)
    assert not any("-sem" in name for name in catalogue("detect") + catalogue("segment"))


# ------------------------------------------------------------------ the API
@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Sem", "Antic", "semuser", "sem@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("semuser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def project(client) -> str:
    made = client.post(
        "/projects", json={"name": "Streets", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    assert made.status_code == 201, made.text
    pictures = [("files", (name, _picture(), "image/png")) for name in ("a.png", "b.png")]
    assert client.post("/projects/Streets/images", files=pictures).status_code == 201
    return "Streets"


def _put_mask(client, project: str, image: str, data: bytes, **params):
    return client.put(
        f"/projects/{project}/images/{image}/mask",
        files={"file": ("m.png", data, "image/png")},
        params=params,
    )


def test_a_label_png_is_saved_as_one_mask_per_class_and_served_back(client, project) -> None:
    saved = _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    assert saved.status_code == 200, saved.text
    annotations = client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
    assert sorted(a["label"] for a in annotations) == ["road", "sky"]
    sky = next(a for a in annotations if a["label"] == "sky")
    assert (
        sky["type"] == "mask" and sky["mask"]["size"] == [HEIGHT, WIDTH] and sky["bbox"] == [0, 0, WIDTH, 10]
    )
    back = client.get(f"/projects/{project}/images/a.png/mask")
    assert back.headers["content-type"] == "image/png"
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(back.content))), _label_map())


def test_saved_masks_never_overlap(client, project) -> None:
    everything = Mask.from_values({"size": [HEIGHT, WIDTH], "counts": [0, HEIGHT * WIDTH]}).as_values()
    top = semantic.encode(_label_map() == 1).as_values()
    saved = client.put(
        f"/projects/{project}/images/b.png/annotations",
        json={"annotations": [{"label": "sky", "mask": top}, {"label": "road", "mask": everything}]},
    )
    assert saved.status_code == 200, saved.text
    found = client.get(f"/projects/{project}/images/b.png/annotations").json()["annotations"]
    areas = {a["label"]: Mask.from_values(a["mask"]).area for a in found}
    assert areas == {"sky": 10 * WIDTH, "road": (HEIGHT - 10) * WIDTH}
    wrong = client.put(
        f"/projects/{project}/images/b.png/annotations",
        json={"annotations": [{"label": "sky", "mask": {"size": [2, 2], "counts": [0, 4]}}]},
    )
    assert wrong.status_code == 400
    shapeless = client.put(
        f"/projects/{project}/images/b.png/annotations", json={"annotations": [{"label": "sky"}]}
    )
    assert shapeless.status_code in (400, 422)


def test_a_mask_is_not_patched_on_its_own(client, project) -> None:
    _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    sky = next(
        a
        for a in client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
        if a["label"] == "sky"
    )
    # Relabelled alone, sky would become a second road mask beside the first.
    patched = client.patch(f"/projects/{project}/annotations/{sky['id']}", json={"label": "road"})
    assert patched.status_code == 400 and "saving the image's annotations" in patched.text
    labels = [
        a["label"] for a in client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
    ]
    assert sorted(labels) == ["road", "sky"]


def test_a_label_png_claiming_a_huge_size_is_refused_before_decoding(client, project) -> None:
    bomb = _put_mask(client, project, "b.png", claimed_png(20_000, 20_000))
    assert bomb.status_code == 400, bomb.text
    with pytest.raises(ValidationFailed, match="size of its image"):
        semantic.read_label_png(claimed_png(5_000, 5_000), HEIGHT, WIDTH)


def test_predictions_are_reviewed_and_accepted_like_any_others(client, project) -> None:
    proposal = semantic.encode(_label_map() == 2).as_values()
    put = client.put(
        f"/projects/{project}/images/b.png/predictions",
        json={"predictions": [{"label": "car", "mask": proposal, "confidence": 0.7}]},
    )
    assert put.status_code == 200, put.text
    proposed = client.get(f"/projects/{project}/images/b.png/mask", params={"predictions": True})
    assert (np.asarray(Image.open(io.BytesIO(proposed.content)))[20:] == 3).all()


def test_mask_routes_are_for_semantic_projects_only(client) -> None:
    client.post("/projects", json={"name": "Boxes", "setup_type": "Bounding Box", "classes": ["a"]})
    client.post("/projects/Boxes/images", files=[("files", ("a.png", _picture(), "image/png"))])
    assert client.get("/projects/Boxes/images/a.png/mask").status_code == 400


def test_export_as_label_pngs_and_coco_stuff_and_import_them_back(client, project) -> None:
    _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    archives = {}
    for fmt in ("MASK", "COCO"):
        response = client.post(
            f"/projects/{project}/exports",
            json={"format": fmt, "split_choices": ["train"], "split_ratios": {"train": 100}},
        )
        assert response.status_code == 200, response.text
        archives[fmt] = response.content
    with zipfile.ZipFile(io.BytesIO(archives["MASK"])) as archive:
        classes = json.loads(archive.read("classes.json"))
        label_png = archive.read("train/labels/a.png")
        assert "train/images/a.png" in archive.namelist()
    assert [c["name"] for c in classes] == ["unlabelled", *CLASSES] and classes[1]["color"] == [128, 0, 0]
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(label_png))), _label_map())
    with zipfile.ZipFile(io.BytesIO(archives["COCO"])) as archive:
        coco = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith(".json"))))
    sky = next(a for a in coco["annotations"] if coco["categories"][a["category_id"] - 1]["name"] == "sky")
    assert sky["area"] == 10 * WIDTH and sky["segmentation"]["size"] == [HEIGHT, WIDTH]

    # Both read back, onto projects whose classes come in another order.
    for fmt, data in archives.items():
        name = f"Again{fmt}"
        made = client.post(
            "/projects",
            json={"name": name, "setup_type": "Semantic Segmentation", "classes": ["car", "road", "sky"]},
        )
        assert made.status_code == 201
        upload = client.post("/uploads").json()["upload_id"]
        client.put(
            f"/uploads/{upload}/chunks",
            files={"chunk": ("data.zip", data)},
            data={"file_id": "f0", "chunk_index": 0},
        )
        client.post(
            f"/uploads/{upload}/files", data={"file_id": "f0", "filename": "data.zip", "total_chunks": 1}
        )
        ingested = client.post(f"/projects/{name}/imports", json={"upload_id": upload})
        assert ingested.status_code in (200, 202), ingested.text
        images = client.get(f"/projects/{name}/images").json()
        assert sorted(i["filename"] for i in images) == ["a.png", "b.png"], fmt
        found = client.get(f"/projects/{name}/images/a.png/annotations").json()["annotations"]
        assert {a["label"]: Mask.from_values(a["mask"]).area for a in found} == {
            "sky": 10 * WIDTH,
            "road": 10 * WIDTH,
        }, fmt


def test_a_version_keeps_the_pixels(client, project) -> None:
    """A commit holds the label map itself: a hole inside the same bounds is a change, and a tag exports it."""
    at = f"/projects/{project}"
    _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    assert client.post(f"{at}/versions/commits", json={"message": "As labelled"}).status_code == 201
    assert client.post(f"{at}/versions/tags", json={"name": "first"}).status_code == 201

    holed = _label_map()
    holed[3:6, 4:8] = 0
    assert _put_mask(client, project, "a.png", _png(holed, "P")).status_code == 200

    def kept() -> int:
        with connection() as conn:
            return conn.execute(select(func.count()).select_from(annotation_blob)).scalar_one()

    before = kept()
    changes = client.get(f"{at}/versions/diff").json()
    assert changes["summary"]["images_changed"] == 1 and changes["summary"]["moved"] == 1
    assert (
        client.get(f"{at}/versions/diff", params={"from": "main", "to": "first"}).json()["summary"]
        == (changes["summary"])
    )
    assert kept() == before  # looking stores no pixels

    body = {"format": "MASK", "split_choices": ["train"], "split_ratios": {"train": 100}}
    for ref, expected in (("first", _label_map()), ("main", holed)):
        response = client.post(f"{at}/exports", json={**body, "ref": ref})
        assert response.status_code == 200, response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            exported = Image.open(io.BytesIO(archive.read("train/labels/a.png")))
            assert np.array_equal(np.asarray(exported), expected), ref


def test_a_version_from_1_6_without_pixels_says_so() -> None:
    old = [{"label": "sky", "kind": "mask", "bbox": [0, 0, 5, 5]}]
    with pytest.raises(ValidationFailed, match="before VisioFirm 2.0"):
        versioning.to_annotations(old)


def _ingest(client, name: str, data: bytes):
    upload = client.post("/uploads").json()["upload_id"]
    client.put(
        f"/uploads/{upload}/chunks",
        files={"chunk": ("data.zip", data)},
        data={"file_id": "f0", "chunk_index": 0},
    )
    client.post(f"/uploads/{upload}/files", data={"file_id": "f0", "filename": "data.zip", "total_chunks": 1})
    return client.post(f"/projects/{name}/imports", json={"upload_id": upload})


def test_one_malformed_coco_mask_is_skipped_not_the_import(client, project) -> None:
    _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    exported = client.post(
        f"/projects/{project}/exports",
        json={"format": "COCO", "split_choices": ["train"], "split_ratios": {"train": 100}},
    ).content
    rebuilt = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(exported)) as source, zipfile.ZipFile(rebuilt, "w") as target:
        for member in source.namelist():
            data = source.read(member)
            if member.endswith(".json"):
                coco = json.loads(data)
                image_id = next(i["id"] for i in coco["images"] if i["file_name"].endswith("a.png"))
                car = next(c["id"] for c in coco["categories"] if c["name"] == "car")
                bad = {"image_id": image_id, "category_id": car, "iscrowd": 0, "bbox": [0, 0, 1, 1]}
                coco["annotations"] += [
                    {**bad, "id": 9001, "segmentation": [[0, 0, 5, 0, 5]]},
                    {**bad, "id": 9002, "segmentation": {"size": [HEIGHT, WIDTH], "counts": [3, 4]}},
                ]
                data = json.dumps(coco).encode()
            target.writestr(member, data)
    made = client.post(
        "/projects", json={"name": "Malformed", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    assert made.status_code == 201
    ingested = _ingest(client, "Malformed", rebuilt.getvalue())
    assert ingested.status_code in (200, 202), ingested.text
    found = client.get("/projects/Malformed/images/a.png/annotations").json()["annotations"]
    assert sorted(a["label"] for a in found) == ["road", "sky"]


def test_semantic_projects_are_a_setup_type() -> None:
    assert get_type(SetupType("Semantic Segmentation").preset_type).kind is AnnotationKind.MASK


# ------------------------------------------------------------------ pre-annotation
def _repo(name: str):
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository

    return ProjectRepository.open(project_root(name))


class _Policy:
    def release(self) -> None: ...


def _run(repo, request):
    from visiofirm.services import preannotate
    from visiofirm.services.jobs import Job, JobHandle

    return preannotate.run_preannotation(repo, request, JobHandle(Job(id="t", kind="t", key="t")))


def test_an_instance_models_masks_become_label_map_predictions(client, monkeypatch) -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.utils import VFPreAnnotator

    client.post(
        "/projects", json={"name": "Painted", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    client.post("/projects/Painted/images", files=[("files", ("a.png", _picture(), "image/png"))])

    class Processor:
        def __init__(self, **kwargs) -> None:
            self.policy = _Policy()

        def process_image(self, image, **kwargs):
            return {
                "boxes": [[0, 0, WIDTH, 10], [0, 20, WIDTH, HEIGHT]],
                "labels": ["sky", "road"],
                "scores": [0.9, 0.6],
                "masks": [_label_map() == 1, _label_map() == 2],
            }

    monkeypatch.setattr(VFPreAnnotator, "ImageProcessor", Processor)
    result = _run(_repo("Painted"), PreannotateRequest(mode="zero-shot", model="tiny"))
    assert result["processed"] == 1 and result["predictions"] == 2
    found = client.get("/projects/Painted/images/a.png/annotations").json()["predictions"]
    assert {a["label"]: a["confidence"] for a in found} == {"sky": 0.9, "road": 0.6}
    assert all(a["type"] == "mask" for a in found)

    # Accepted like any prediction: the masks become the image's annotations.
    accepted = client.post("/projects/Painted/predictions/accept", json={})
    assert accepted.status_code == 200, accepted.text
    png = client.get("/projects/Painted/images/a.png/mask").content
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(png))), _label_map())


def test_a_semantic_model_runs_instead_of_the_detector(client, monkeypatch) -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.inference.semantic import ClassMap
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services import preannotate

    client.post(
        "/projects", json={"name": "Scened", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    client.post("/projects/Scened/images", files=[("files", ("a.png", _picture(), "image/png"))])

    class Model:
        policy = _Policy()

        def predict(self, image: Image.Image) -> ClassMap:
            assert image.size == (WIDTH, HEIGHT)
            return ClassMap(_label_map().astype(np.int32), {0: "wall", 1: "sky", 2: "road"}, {1: 0.8, 2: 0.7})

    monkeypatch.setattr(preannotate, "_semantic_model", lambda request, setup_type: Model())
    result = _run(_repo("Scened"), PreannotateRequest(mode="custom-model", model="segformer-b0-ade"))
    assert result["predictions"] == 2
    found = client.get("/projects/Scened/images/a.png/annotations").json()["predictions"]
    assert {a["label"] for a in found} == {"sky", "road"}
    assert all(a["origin"] == "model:segformer-b0-ade" for a in found)


# ------------------------------------------------------------------ the agent
def test_the_agent_reads_coverage_and_paints_with_one_click(client, project, monkeypatch) -> None:
    from visiofirm.services.click_segment import SEGMENTER, ClickResult

    _put_mask(client, project, "a.png", _png(_label_map(), "P"))

    def call(tool: str, **arguments):
        out = client.post(
            f"/agent/tools/{tool}", json={"arguments": {"project": project, **arguments}}
        ).json()
        assert not out["isError"], (tool, out["content"][0]["text"])
        return out["structuredContent"]

    read = call("get_annotations", image="a.png")
    assert read["labelled_fraction"] == pytest.approx(20 / 30, abs=1e-3)
    assert {a["label"]: a["pixels"] for a in read["annotations"]} == {"sky": 10 * WIDTH, "road": 10 * WIDTH}

    car = np.zeros((HEIGHT, WIDTH), dtype=bool)
    car[12:18, 5:15] = True
    monkeypatch.setattr(SEGMENTER, "click", lambda *args, **kwargs: ClickResult(car, 0.95, "stub"))
    painted = call("segment", image="a.png", points=[[10, 15]], save_as_prediction="car")
    assert (
        painted["pixels"] == 60 and painted["bbox"] == [5, 12, 10, 6] and painted["saved_as_prediction"] == 1
    )
    proposals = client.get(f"/projects/{project}/images/a.png/annotations").json()["predictions"]
    assert any(a["label"] == "car" and a["type"] == "mask" for a in proposals)
    view = client.post(
        "/agent/tools/view_image", json={"arguments": {"project": project, "image": "a.png"}}
    ).json()
    assert not view["isError"] and view["content"][1]["mimeType"] == "image/jpeg"


def test_running_out_of_gpu_memory_stops_the_run_to_resume_on_cpu(client, monkeypatch) -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.utils import VFPreAnnotator

    client.post(
        "/projects", json={"name": "Squeezed", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    pictures = [("files", (name, _picture(), "image/png")) for name in ("a.png", "b.png")]
    client.post("/projects/Squeezed/images", files=pictures)

    class OutOfMemoryError(RuntimeError):
        pass

    class Processor:
        def __init__(self, device: str, **kwargs) -> None:
            self.policy = _Policy()
            self.device = device

        def process_image(self, image, **kwargs):
            if self.device == "cuda":
                raise OutOfMemoryError("CUDA out of memory. Tried to allocate 2.00 GiB")
            return {
                "boxes": [[0, 0, WIDTH, 10]],
                "labels": ["sky"],
                "scores": [0.9],
                "masks": [_label_map() == 1],
            }

    monkeypatch.setattr(VFPreAnnotator, "ImageProcessor", Processor)
    # Not one image skipped after another: the run ends, for the job to say why.
    with pytest.raises(OutOfMemoryError):
        _run(_repo("Squeezed"), PreannotateRequest(mode="zero-shot", model="tiny", device="cuda"))
    # Resumed on the CPU, it does the images still pending.
    result = _run(_repo("Squeezed"), PreannotateRequest(mode="zero-shot", model="tiny", device="cpu"))
    assert result["processed"] == 2 and result["skipped"] == 0
