"""An archive holds every file of the project, wherever it is kept, or says which are gone."""

from __future__ import annotations

import errno
import io
import json
import warnings
import zipfile
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
import yaml
from media_site import Bucket, Site, film, four_pictures, media_site, picture

from visiofirm.accounts.access import project_root
from visiofirm.db import tables
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.errors import NotFound, StorageFull, StorageUnavailable
from visiofirm.imageplot import VFImagePlot
from visiofirm.inference.tracking.methods import TrackSettings
from visiofirm.plugins import registry
from visiofirm.sdk import MissingFilesWarning
from visiofirm.services import similarity
from visiofirm.services.exports.archive import (
    exporting,
    missing_header,
    missing_in,
    new_archive,
    note_missing,
)
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.scenes import stored, support
from visiofirm.services.tracking.running import run_tracking

LIST = "missing_files.txt"


def _names(archive: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(archive)) as opened:
        return opened.namelist()


def _pictures(archive: bytes) -> set[str]:
    return {Path(name).name for name in _names(archive) if name.endswith(".png")}


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    with media_site("wholeexport") as found:
        yield found


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Bucket:
    found = Bucket()
    monkeypatch.setattr(registry, "storage", found)
    return found


@pytest.fixture
def project(site: Site, bucket: Bucket, request: pytest.FixtureRequest) -> str:
    """Three annotated pictures and one without annotations, which only the storage has."""
    name = f"Whole{abs(hash(request.node.name)) % 10**9}"
    four_pictures(site, name)
    bucket.alone()
    return name


FORMATS = [
    "COCO", "YOLO", "PASCAL_VOC", "CSV", "CVAT_XML", "LABELME", "LABEL_STUDIO",
]  # fmt: skip


@pytest.mark.parametrize("fmt", FORMATS)
def test_an_export_has_the_pictures_that_only_the_storage_has(site, project, bucket, fmt):
    answer = site.export(project, format=fmt)
    assert answer.status_code == 200, answer.text
    assert _pictures(answer.content) == {"a.png", "b.png", "c.png"}
    assert "X-Missing-Files" not in answer.headers and LIST not in _names(answer.content)
    assert sorted(bucket.fetched) == ["a.png", "b.png", "c.png"]  # each once
    assert not list((project_root(project) / "images").iterdir())  # and no second copy stays


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_picture_that_is_gone_is_left_out_with_its_labels_and_named(site, project, bucket, fmt):
    bucket.loses("b.png")
    answer = site.export(project, format=fmt)
    assert answer.status_code == 200, answer.text
    assert json.loads(answer.headers["X-Missing-Files"]) == {"count": 1, "names": ["b.png"]}
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        assert archive.read(LIST).decode() == "b.png\n"
        assert archive.testzip() is None
        labels = [name for name in archive.namelist() if not name.endswith(".png") and name != LIST]
        assert not any(Path(name).stem == "b" for name in labels)
        assert not any(b"b.png" in archive.read(name) for name in labels)
    assert _pictures(answer.content) == {"a.png", "c.png"}


def test_an_outage_of_the_storage_fails_what_needs_files(site, project, bucket):
    bucket.down = True
    for answer in (
        site.export(project),
        site.api.post(f"/projects/{project}/images/archive", json={"images": ["a.png"]}),
    ):
        assert answer.status_code == 503 and answer.json()["error"] == "storage_unavailable"
        assert "storage does not answer" in answer.json()["detail"] and "s3" not in answer.text
    assert site.export(project, format="VISIOFIRM_JSONL").status_code == 200  # holds no pictures
    body = {"action": "export", "format": "COCO", "images": ["a.png"]}
    job = site.job(site.api.post(f"/projects/{project}/images/bulk", json=body).json()["id"])
    assert job["state"] == "failed" and "storage does not answer" in job["detail"]


def test_an_export_of_nothing_but_gone_pictures_is_refused(site, project, bucket):
    bucket.loses("b.png")
    answer = site.export(project, images=["b.png"])
    assert answer.status_code == 400 and answer.json()["context"]["missing"] == ["b.png"]


def test_a_picture_filtered_out_or_without_annotations_is_not_missing(site, project, bucket):
    bucket.loses("b.png")
    bucket.loses("d.png")
    answer = site.export(project, images=["a.png", "d.png"])
    assert "X-Missing-Files" not in answer.headers and _pictures(answer.content) == {"a.png"}


def test_the_job_the_assistant_and_the_sdk_say_what_is_missing(site, project, bucket, tmp_path):
    bucket.loses("b.png")
    expected = {"count": 1, "names": ["b.png"]}
    body = {"action": "export", "format": "COCO", "images": ["a.png", "b.png"]}
    job = site.job(site.api.post(f"/projects/{project}/images/bulk", json=body).json()["id"])
    assert job["result"]["missing"] == expected
    kept = site.api.get(job["result"]["url"].removeprefix("/api/v1"))
    assert json.loads(kept.headers["X-Missing-Files"]) == expected

    asked = {"arguments": {"project": project, "format": "COCO"}}
    told = site.api.post("/agent/tools/export_dataset", json=asked)
    assert told.status_code == 200 and '"missing"' in told.text and "b.png" in told.text

    mine = site.sdk.project(project)
    with pytest.warns(MissingFilesWarning, match=r"1 file\(s\).*b\.png"):
        archive = mine.export(format="COCO")
    assert LIST in _names(archive)
    with pytest.warns(MissingFilesWarning, match="b.png"):
        mine.export(format="COCO", to=tmp_path / "out.zip")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        mine.export(format="COCO", images=["a.png"])


def test_a_clone_says_what_it_lacks(site, project, bucket, tmp_path, monkeypatch, capsys):
    from visiofirm.cli import main

    bucket.loses("b.png")
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO("pw\n"))
    assert main(["login", site.url, "--username", "wholeexport", "--password-stdin"]) == 0
    capsys.readouterr()
    assert main(["clone", project, "mine"]) == 0
    said = capsys.readouterr().err
    assert "b.png" in said and "MissingFilesWarning" not in said
    assert (tmp_path / "mine" / LIST).read_text(encoding="utf-8") == "b.png\n"


def test_downloaded_images_come_from_the_storage_too(site, project, bucket):
    bucket.loses("b.png")
    body = {"images": ["a.png", "b.png", "d.png", "never.png"]}
    answer = site.api.post(f"/projects/{project}/images/archive", json=body)
    assert _pictures(answer.content) == {"a.png", "d.png"}
    assert json.loads(answer.headers["X-Missing-Files"])["names"] == ["never.png", "b.png"]
    assert not list((project_root(project) / "images").iterdir())


def test_a_version_names_the_images_deleted_since(site, project):
    committed = site.api.post(f"/projects/{project}/versions/commits", json={"message": "all"})
    assert committed.status_code in (200, 201), committed.text
    gone = site.api.request("DELETE", f"/projects/{project}/images", json={"images": ["b.png"]})
    assert gone.status_code == 200, gone.text
    answer = site.export(project, ref=committed.json()["sha"])
    assert json.loads(answer.headers["X-Missing-Files"]) == {"count": 1, "names": ["b.png"]}
    assert "X-Missing-Files" not in site.export(project).headers


def test_a_version_names_a_deleted_image_only_when_it_was_asked_for(site, project):
    made = site.api.post(f"/projects/{project}/versions/commits", json={"message": "all"}).json()["sha"]
    site.api.request("DELETE", f"/projects/{project}/images", json={"images": ["b.png"]})
    assert "X-Missing-Files" not in site.export(project, ref=made, images=["a.png"]).headers
    asked = site.export(project, ref=made, images=["a.png", "b.png"])
    assert json.loads(asked.headers["X-Missing-Files"]) == {"count": 1, "names": ["b.png"]}


# ---------------------------------------------------------------- videos and scenes
@pytest.fixture
def clip(site: Site, bucket: Bucket, tmp_path: Path, request: pytest.FixtureRequest) -> str:
    name = f"Clip{abs(hash(request.node.name)) % 10**9}"
    site.sdk.create_project(
        name,
        setup_type="Video Segmentation",
        classes=["a"],
        files=[film(tmp_path / f"{key}.mp4") for key in ("clip", "other")],
    )
    repo = ProjectRepository.open(project_root(name))
    shape = Polygon.from_flat([5, 5, 50, 5, 50, 40, 5, 40])
    drawn = Annotation(label="a", kind=AnnotationKind.POLYGON, polygon=shape)
    for video in repo.videos.all():
        repo.annotations.replace(repo.videos.frame_image_id(video.video_id, 2), [drawn], user_id=1)
    return name


@pytest.mark.parametrize("fmt", ["COCO_VIDEO", "MASK_SEQUENCE", "MASK_VIDEO"])
def test_a_video_export_reads_the_video_from_the_storage(site, clip, bucket, fmt):
    assert [Path(path).name for path in bucket.held] == [
        "clip.mp4",
        "other.mp4",
    ]  # an upload reaches the storage
    bucket.alone()
    whole = site.export(clip, format=fmt, extract_frames=True)
    assert whole.status_code == 200 and "X-Missing-Files" not in whole.headers, whole.text
    assert bucket.fetched and set(bucket.fetched) == {"clip.mp4", "other.mp4"}
    bucket.down = True
    assert site.export(clip, format=fmt, extract_frames=True).status_code == 503
    bucket.down = False
    bucket.loses("clip.mp4")
    lacking = site.export(clip, format=fmt, extract_frames=True)
    assert json.loads(lacking.headers["X-Missing-Files"]) == {"count": 1, "names": ["clip.mp4"]}
    bucket.loses("other.mp4")
    none = site.export(clip, format=fmt)
    assert none.status_code == 400 and none.json()["context"]["missing"] == ["clip.mp4", "other.mp4"]


def test_an_unreadable_video_is_named_by_what_could_not_be_made(site, clip, bucket):
    path = next(path for path in bucket.held if path.endswith("clip.mp4"))
    Path(path).write_bytes(b"no video")
    answer = site.export(clip, format="MASK_VIDEO")
    assert json.loads(answer.headers["X-Missing-Files"])["names"] == ["masks/clip.mp4_mask_video.mp4"]


def test_tracking_and_plotting_read_from_the_storage(site, clip, project, bucket, tmp_path):
    pytest.importorskip("matplotlib", reason="needs the plots extra")
    repo = ProjectRepository.open(project_root(clip))
    video = repo.videos.all()[0]
    box = Annotation(label="a", kind=AnnotationKind.RECT, box=BBox(10, 10, 20, 20))
    settings = TrackSettings(tracker_type="mil")
    bucket.alone()
    assert run_tracking(repo, video, {0: [box]}, 3, settings).frames
    bucket.loses("clip.mp4")
    with pytest.raises(NotFound, match="Failed to open video"):
        run_tracking(repo, video, {0: [box]}, 3, settings)

    pictures = ProjectRepository.open(project_root(project))
    out = tmp_path / "plot.png"
    VFImagePlot(pictures, image_name="a.png", output_path=str(out)).plot()
    assert out.is_file()
    bucket.loses("b.png")
    with pytest.raises(NotFound, match="missing from disk"):
        VFImagePlot(pictures, image_name="b.png", output_path=str(out)).plot()


def test_a_scene_whose_file_is_gone_is_left_out_of_its_export(site, bucket, tmp_path):
    from test_scenes import _ready, ply_bytes, room

    if support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    files = [tmp_path / "a.ply", tmp_path / "b.ply"]
    for path in files:
        path.write_bytes(ply_bytes(*room(500)))
    site.sdk.create_project("Scenes", setup_type="3D Scene", classes=["a"], files=files)
    box = {"cx": 1, "cy": 1, "cz": 1, "length": 1, "width": 1, "height": 1, "yaw": 0.0}
    for path in files:
        _ready(site.api, "Scenes", path.name)
        body = {"annotations": [{"label": "a", "box3d": box}]}
        put = site.api.put(f"/projects/Scenes/images/{path.name}/annotations", json=body)
        assert put.status_code == 200, put.text
    repo = ProjectRepository.open(project_root("Scenes"))

    def nothing_here() -> None:
        bucket.alone()
        for record in repo.images.all():
            stored.converted_path(repo, record.image_id).unlink(missing_ok=True)

    nothing_here()
    whole = site.export("Scenes", format="KITTI_3D")
    assert whole.status_code == 200 and "X-Missing-Files" not in whole.headers, whole.text
    nothing_here()
    bucket.loses("b.ply")
    lacking = site.export("Scenes", format="KITTI_3D")
    assert json.loads(lacking.headers["X-Missing-Files"]) == {"count": 1, "names": ["b.ply"]}
    assert {"train/label_2/a.txt"} == {name for name in _names(lacking.content) if "label_2/" in name}


# ---------------------------------------------------------------- work on many images
class _Embedder:
    def images(self, pictures: list) -> np.ndarray:
        return np.ones((len(pictures), 4), dtype=np.float32)


def test_a_run_over_many_images_stops_at_an_outage_and_leaves_no_copy(site, project, bucket, monkeypatch):
    repo = ProjectRepository.open(project_root(project))
    monkeypatch.setattr(similarity, "embedder", _Embedder)
    bucket.down = True
    with pytest.raises(StorageUnavailable):
        similarity.embed_project(repo)
    bucket.down = False
    bucket.loses("b.png")
    done = similarity.embed_project(repo)
    assert done.embedded == 3 and done.unreadable == ["b.png"]
    assert done.skipped.reasons == {"Its file is gone": 1}
    assert not list(repo.images_dir.iterdir())


@pytest.mark.parametrize("outage", [True, False])
def test_ocr_over_many_images_tells_an_outage_from_a_bad_image(site, bucket, monkeypatch, outage):
    from fake_models import read_with
    from ocr_fixtures import FakeOcr

    from visiofirm.schemas.predictions import PreannotateRequest
    from visiofirm.services.preannotate.running import run_preannotation

    name = f"Texts{outage}"
    site.api.post("/projects", json={"name": name, "setup_type": "Text Recognition (OCR)", "classes": []})
    files = [("files", (f"{key}.png", picture(40), "image/png")) for key in "ab"]
    assert site.api.post(f"/projects/{name}/images", files=files).json()["added"] == 2
    read_with(monkeypatch, FakeOcr())
    bucket.alone()
    bucket.loses("b.png")
    bucket.down = outage
    repo = ProjectRepository.open(project_root(name))
    handle = JobHandle(Job(id="ocr", kind="preannotate", key="k"))
    if outage:
        with pytest.raises(StorageUnavailable):
            run_preannotation(repo, PreannotateRequest(mode="ocr"), handle)
    else:
        result = run_preannotation(repo, PreannotateRequest(mode="ocr"), handle)
        assert (result["processed"], result["skipped"], result["skipped_images"]) == (1, 1, ["b.png"])


def test_a_split_that_lost_every_picture_is_not_in_data_yaml(site, project, bucket):
    """Ultralytics stops at a folder that data.yaml names and the archive lacks."""
    repo = ProjectRepository.open(project_root(project))
    split = image.update().where(image.c.project_id == repo.project_id)
    with transaction() as conn:
        conn.execute(split.values(split="train"))
        conn.execute(split.where(image.c.path.like("%b.png")).values(split="val"))
    body = {"format": "YOLO", "split_choices": ["train", "val"], "split_ratios": {"train": 50, "val": 50}}

    def described() -> dict:
        with zipfile.ZipFile(io.BytesIO(site.export(project, **body).content)) as archive:
            return yaml.safe_load(archive.read("data.yaml"))

    assert (described()["train"], described()["val"]) == ("train/images", "val/images")
    bucket.loses("b.png")
    assert (described()["train"], described()["val"]) == ("train/images", "train/images")


def test_a_mask_video_that_ends_early_is_named(site, clip, bucket):
    """More frames than can be read are known, as of a file that was damaged since."""
    with transaction() as conn:
        conn.execute(tables.video.update().values(frame_count=tables.video.c.frame_count + 5))
    answer = site.export(clip, format="MASK_VIDEO", videos=[next(iter(bucket.held))])
    [said] = json.loads(answer.headers["X-Missing-Files"])["names"]
    assert said == "masks/clip.mp4_mask_video.mp4: frames 8 to 12"


def test_every_name_is_read_back_as_it_is(tmp_path):
    names = ["a\nb.png", "c\u2028d.png", "e\u0085f.png", 'g"h\\n.png', "\udc80.png", "\u00e9.png"]
    with exporting(tmp_path) as files:
        for name in names:
            note_missing(name)
        archive = new_archive()
        zipfile.ZipFile(archive, "w").close()
        files.save(archive, tmp_path / "out.zip")
    assert missing_in(tmp_path / "out.zip").names == names


def test_the_header_names_as_many_files_as_fit(tmp_path):
    with exporting(tmp_path) as files:
        for number in range(30):
            note_missing(f"{number:02}" + "\u00e9" * 100)
        archive = new_archive()
        zipfile.ZipFile(archive, "w").close()
        files.save(archive, tmp_path / "out.zip")
    [said] = missing_header(tmp_path / "out.zip").values()
    assert said.isascii() and len(said) < 4100
    told = json.loads(said)
    assert told["count"] == 30 and [name[:2] for name in told["names"]] == [
        "00",
        "01",
        "02",
        "03",
        "04",
        "05",
    ]


def test_a_full_disk_is_said_while_writing_and_while_fetching(site, project, bucket, monkeypatch):
    bucket.full = True
    archive = {"images": ["a.png"]}
    for answer in (site.export(project), site.api.post(f"/projects/{project}/images/archive", json=archive)):
        assert answer.status_code == 507 and answer.json()["error"] == "insufficient_storage", answer.text
    monkeypatch.setattr(similarity, "embedder", _Embedder)
    with pytest.raises(StorageFull):
        similarity.embed_project(ProjectRepository.open(project_root(project)))
    bucket.full = False

    def no_room(*_args: object, **_more: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(zipfile.ZipFile, "writestr", no_room)
    answer = site.export(project)
    assert answer.status_code == 507 and "disk" in answer.json()["detail"]
