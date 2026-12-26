"""Files that come into a project whose media lives in an object storage: names, batches cut off, retries."""

from __future__ import annotations

import json
import os
import pydoc
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from media_site import Bucket, Site, film, four_pictures, media_site, picture

from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import get_user_by_username
from visiofirm.config import get_settings
from visiofirm.db.images import Images
from visiofirm.db.repository import ProjectRepository
from visiofirm.plugins import registry
from visiofirm.projects import process_local_data_path
from visiofirm.services import project_settings
from visiofirm.services.media import deletion, placing

TAKEN = "the project already has a file with this name"


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    with media_site("mediauploads") as found:
        yield found


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Bucket:
    found = Bucket()
    monkeypatch.setattr(registry, "storage", found)
    return found


@pytest.fixture
def project(site: Site, bucket: Bucket, request: pytest.FixtureRequest) -> str:
    name = four_pictures(site, f"Names{abs(hash(request.node.name)) % 10**9}")
    bucket.alone()
    return name


# ---------------------------------------------------------------- names that are taken
def _direct(site: Site, project: str, name: str, data: bytes) -> list[str]:
    files = [("files", (name, data, "image/png"))]
    answer = site.api.post(f"/projects/{project}/images", files=files)
    assert answer.status_code == 201 and answer.json()["added"] == 0, answer.text
    return answer.json()["rejected"]


def _staged(site: Site, name: str, data: bytes) -> str:
    upload = site.api.post("/uploads").json()["upload_id"]
    sent = {"chunk": (name, data)}
    form = {"file_id": "f", "chunk_index": 0, "filename": name}
    assert site.api.put(f"/uploads/{upload}/chunks", files=sent, data=form).status_code < 300
    whole = {"file_id": "f", "filename": name, "total_chunks": 1}
    assert site.api.post(f"/uploads/{upload}/files", data=whole).status_code < 300
    return upload


def _chunked(site: Site, project: str, name: str, data: bytes) -> list[str]:
    body = {"upload_id": _staged(site, name, data)}
    answer = site.api.post(f"/projects/{project}/imports", json=body)
    assert answer.status_code < 300 and answer.json()["new_images"] == 0, answer.text
    assert answer.json()["new_videos"] == 0
    return [one["filename"] for one in answer.json()["rejected"] if one["reason"] == TAKEN]


def _assistant(site: Site, project: str, name: str, data: bytes) -> list[str]:
    asked = {"arguments": {"project": project, "upload_id": _staged(site, name, data)}}
    answer = site.api.post("/agent/tools/import_upload", json=asked)
    assert answer.status_code == 200 and TAKEN in answer.text, answer.text
    return [name]


def _from_python(site: Site, project: str, name: str, data: bytes) -> list[str]:
    folder = get_settings().tmp_dir / f"given-{time.monotonic_ns()}"
    folder.mkdir(parents=True)
    (folder / name).write_bytes(data)
    process_local_data_path(ProjectRepository.open(project_root(project)), str(folder))
    process_local_data_path(ProjectRepository.open(project_root(project)), str(folder / name))
    return [name]


@pytest.mark.parametrize("way", [_direct, _chunked, _assistant, _from_python])
def test_a_name_whose_file_only_the_storage_has_is_taken(site, project, bucket, way):
    """The labels of b.png would otherwise be on other pixels, and the picture lost."""
    before = dict(bucket.held)
    assert way(site, project, "b.png", picture(250)) == ["b.png"]
    assert bucket.held == before
    assert site.api.get(f"/projects/{project}/images").status_code == 200
    path = next(path for path in before if path.endswith("b.png"))
    assert not Path(path).exists() or Path(path).read_bytes() == before[path]


class _Rar:
    """Unpacks as ``rarfile`` does, which nothing here can write: each file keeps the date it had."""

    def __init__(self, archive: Path) -> None:
        self.data = archive.read_bytes()

    def __enter__(self) -> _Rar:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def extractall(self, folder: Path) -> None:
        (folder / "old.png").write_bytes(self.data)
        os.utime(folder / "old.png", (0, 0))


@pytest.mark.parametrize("given", ["old.png", "old.rar", "."])
def test_an_imported_picture_is_as_old_as_its_import(site, project, tmp_path, monkeypatch, given):
    """A rule on how long pictures are kept goes by the file's date."""
    monkeypatch.setattr("visiofirm.projects.rarfile.RarFile", _Rar)
    (tmp_path / "old.png").write_bytes(picture(251))
    (tmp_path / "old.rar").write_bytes(picture(251))
    for name in ("old.png", "old.rar"):
        os.utime(tmp_path / name, (0, 0))
    repo = ProjectRepository.open(project_root(project))
    process_local_data_path(repo, str(tmp_path / given))
    kept = Path(repo.images.named("old.png").path)
    assert kept.stat().st_mtime > time.time() - 60


def test_a_video_and_a_scene_whose_name_is_taken(site, bucket, tmp_path):
    from test_scenes import ply_bytes, room

    from visiofirm.services.scenes import support

    kinds = {"clip.mp4": ("Video Detection", film(tmp_path / "clip.mp4").read_bytes())}
    if not support.missing_modules():
        kinds["room.ply"] = ("3D Scene", ply_bytes(*room(500)))
    for name, (setup, data) in kinds.items():
        (tmp_path / name).write_bytes(data)
        folder = f"Taken{name[:4]}"
        site.sdk.create_project(folder, setup_type=setup, classes=["a"], files=[tmp_path / name])
        bucket.alone()
        before = dict(bucket.held)
        assert _chunked(site, folder, name, data) == [name]
        assert bucket.held == before


def test_two_servers_that_take_one_name_at_once_keep_one_picture(site, project, bucket, monkeypatch):
    """The other server's upload is recorded after this one looked, and before it writes."""
    repo = ProjectRepository.open(project_root(project))
    path = repo.images.path("new.png")
    theirs = picture(1)
    insert = Images.add

    def beaten(self: Images, entries: list) -> set[str]:
        insert(self, [(path, 32, 24)])
        bucket.held[path] = theirs
        return insert(self, entries)

    monkeypatch.setattr(Images, "add", beaten)
    assert _direct(site, project, "new.png", picture(2)) == ["new.png"]
    assert bucket.held[path] == theirs and not Path(path).exists()  # it is fetched when asked for


def test_an_upload_that_the_storage_did_not_take_leaves_the_name_free(site, project, bucket):
    files = [("files", ("late.png", picture(3), "image/png"))]
    bucket.down = True
    answer = site.api.post(f"/projects/{project}/images", files=files)
    assert answer.status_code == 503 and "s3" not in answer.text
    bucket.down = False
    assert site.api.post(f"/projects/{project}/images", files=files).json()["added"] == 1


def _labels(site: Site, project: str, name: str) -> list:
    return site.api.get(f"/projects/{project}/images/{name}/annotations").json()["annotations"]


def _stops_at(bucket: Bucket, name: str, then: Callable[[], object] = lambda: None) -> None:
    def sending(path: str) -> None:
        if Path(path).name == name:
            then()
            raise ConnectionError("s3.internal refused")

    bucket.while_sending = sending


def _five(shade: int = 0) -> list:
    return [("files", (f"n{n}.png", picture(shade + n), "image/png")) for n in range(5)]


def _told(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    told: list[int] = []
    monkeypatch.setattr(placing.events, "emit", lambda action, **more: told.append(more["count"]))
    return told


def test_a_picture_is_listed_once_its_turn_to_be_stored_has_come(site, project, bucket, monkeypatch):
    repo = ProjectRepository.open(project_root(project))
    seen: list[int] = []
    bucket.while_sending = lambda path: seen.append(repo.browser.counts().total)
    assert site.api.post(f"/projects/{project}/images", files=_five()).json()["added"] == 5
    assert seen == [5, 6, 7, 8, 9]


def test_a_batch_that_the_storage_cuts_off_keeps_and_tells_what_got_in(site, project, bucket, monkeypatch):
    told = _told(monkeypatch)
    _stops_at(bucket, "n2.png")
    answer = site.api.post(f"/projects/{project}/images", files=_five())
    assert answer.status_code == 503 and told == [2]
    assert answer.json()["context"]["not_added"] == ["n2.png", "n3.png", "n4.png"]
    assert "2 of 5" in answer.json()["detail"] and "n2.png, n3.png, n4.png" in answer.json()["detail"]
    bucket.while_sending = lambda path: None
    again = site.api.post(f"/projects/{project}/images", files=_five(100)).json()
    assert (again["added"], again["rejected"]) == (3, ["n0.png", "n1.png"])


def test_a_picture_that_somebody_labelled_meanwhile_is_kept(site, project, bucket):
    def label() -> None:
        body = {"annotations": [{"label": "a", "bbox": [2, 2, 10, 10]}]}
        sent = site.api.put(f"/projects/{project}/images/n1.png/annotations", json=body)
        assert sent.status_code == 200, sent.text

    _stops_at(bucket, "n1.png", label)
    answer = site.api.post(f"/projects/{project}/images", files=_five())
    context = answer.json()["context"]
    assert answer.status_code == 503 and context["not_in_storage"] == ["n1.png"]
    assert context["not_added"] == ["n2.png", "n3.png", "n4.png"]
    assert "not in the storage yet" in answer.json()["detail"]
    assert len(_labels(site, project, "n1.png")) == 1
    assert (project_root(project) / "images" / "n1.png").read_bytes() == picture(1)


@pytest.mark.parametrize("setup", ["Bounding Box", "Video Detection"])
def test_an_import_that_the_storage_cut_off_takes_the_rest_the_next_time(site, bucket, tmp_path, setup):
    video = setup.startswith("Video")
    ending = "mp4" if video else "png"
    data = [film(tmp_path / f"{n}.mp4", 4 + n).read_bytes() if video else picture(n) for n in range(3)]
    name = f"Again{ending}"
    site.sdk.create_project(name, setup_type=setup, classes=["a"])
    upload = site.api.post("/uploads").json()["upload_id"]
    parts = [("files", (f"f{n}.{ending}", data[n])) for n in range(3)]
    parts.append(("files", ("metadata.json", json.dumps({f"f0.{ending}": {"site": "north"}}).encode())))
    parts.append(("files", ("broken.zip", b"no archive")))
    stored = site.api.post(f"/uploads/{upload}/batch", files=parts).json()
    assert not stored["rejected"], stored
    body = {"upload_id": upload}
    _stops_at(bucket, f"f1.{ending}")
    first = site.api.post(f"/projects/{name}/imports", json=body)
    assert first.status_code == 503
    assert first.json()["context"]["not_added"] == [f"f1.{ending}", f"f2.{ending}"]
    bucket.while_sending = lambda path: None
    again = site.api.post(f"/projects/{name}/imports", json=body).json()
    assert again["new_images"] + again["new_videos"] == 2
    assert [one["filename"] for one in again["rejected"]] == ["broken.zip"]
    assert sorted(Path(path).name for path in bucket.held if name in Path(path).parts) == [
        f"f{n}.{ending}" for n in range(3)
    ]
    assert {Path(path).name: held for path, held in bucket.held.items() if name in Path(path).parts} == {
        f"f{n}.{ending}": data[n] for n in range(3)
    }
    assert site.api.post(f"/projects/{name}/imports", json=body).status_code == 404
    repo = ProjectRepository.open(project_root(name))
    records = repo.videos.all() if video else repo.images.all()
    assert len(records) == 3


@pytest.mark.parametrize("setup", ["Bounding Box", "Video Detection"])
@pytest.mark.parametrize(
    "before",
    [
        "visiofirm.services.media.placing.put_in_place",
        "visiofirm.services.media.incoming.add",
        "visiofirm.db.videos.Videos.register_frames",
        "visiofirm.services.imports.project.ClassesSince",
        "visiofirm.services.imports.project.store_tracks",
    ],
)
def test_an_import_into_a_project_that_is_deleted_meanwhile(site, tmp_path, monkeypatch, setup, before):
    """Whenever it goes: the answer is no success, no folder is left, and the upload is there for another."""
    names = [f"Goes{abs(hash((setup, before))) % 10**9}", f"Stays{abs(hash((setup, before))) % 10**9}"]
    for name in names:
        site.sdk.create_project(name, setup_type=setup, classes=["a"])
    video = setup.startswith("Video")
    if before.endswith("register_frames") and not video:
        pytest.skip("Pictures have no frames")
    if before.endswith("store_tracks") and not video:
        before = before.replace("store_tracks", "store_objects")
    media = ("v.mp4", film(tmp_path / "v.mp4").read_bytes()) if video else ("v.png", picture(1))
    box = '<box label="a" frame="0" xtl="1" ytl="1" xbr="9" ybr="9" outside="0"/>'
    drawn = f'<track id="0" label="a">{box}</track>' if video else f'<image name="v.png">{box}</image>'
    labels = f"<annotations><meta><task><name>v.mp4</name></task></meta>{drawn}</annotations>"
    upload = site.api.post("/uploads").json()["upload_id"]
    parts = [("files", media), ("files", ("v.xml", labels.encode()))]
    assert not site.api.post(f"/uploads/{upload}/batch", files=parts).json()["rejected"]
    real = pydoc.locate(before)

    def deleted_first(*args: object, **options: object) -> object:
        monkeypatch.undo()
        owner = get_user_by_username("mediauploads")
        project_settings.delete(names[0], owner.id)
        return real(*args, **options)

    monkeypatch.setattr(before, deleted_first)
    body = {"upload_id": upload}
    answer = site.api.post(f"/projects/{names[0]}/imports", json=body)
    assert answer.status_code == 404 and answer.json()["detail"].startswith("Project "), answer.text
    assert not project_root(names[0]).exists()
    again = site.api.post(f"/projects/{names[1]}/imports", json=body)
    assert again.status_code == 200, again.text


def test_a_project_that_could_not_be_created_can_be_created_again(site, bucket):
    upload = site.api.post("/uploads").json()["upload_id"]
    parts = [("files", (f"f{n}.png", picture(n))) for n in range(3)]
    site.api.post(f"/uploads/{upload}/batch", files=parts)
    body = {"name": "MadeAgain", "setup_type": "Bounding Box", "classes": ["a"], "upload_id": upload}
    _stops_at(bucket, "f1.png")
    assert site.api.post("/projects", json=body).status_code == 503
    bucket.while_sending = lambda path: None
    made = site.api.post("/projects", json=body)
    assert made.status_code == 201 and made.json()["image_count"] == 3


def test_an_upload_with_nothing_in_it_is_no_success(site, project, bucket):
    upload = site.api.post("/uploads").json()["upload_id"]
    answer = site.api.post(f"/projects/{project}/imports", json={"upload_id": upload})
    assert answer.status_code == 400 and "no files left" in answer.json()["detail"]


def test_a_name_lost_before_the_storage_failed_leaves_no_file_of_ours(site, project, bucket, monkeypatch):
    """This server would show our pixels under the other server's record."""
    repo = ProjectRepository.open(project_root(project))
    path = repo.images.path("n0.png")
    insert = Images.add

    def beaten(self: Images, entries: list) -> set[str]:
        if entries[0][0] == path:
            insert(self, [(path, 32, 24)])
        return insert(self, entries)

    monkeypatch.setattr(Images, "add", beaten)
    _stops_at(bucket, "n1.png")
    assert site.api.post(f"/projects/{project}/images", files=_five()).status_code == 503
    assert not Path(path).exists()


def test_names_that_are_taken_are_answered_without_asking_the_storage(site, project, bucket):
    """A storage that hangs kept other requests waiting, and a healthy one sent a whole video for a sentence."""
    bucket.loses("b.png")
    taken = [("files", (name, picture(9), "image/png")) for name in ("a.png", "b.png")]
    for down in (False, True):
        bucket.down = down
        direct = site.api.post(f"/projects/{project}/images", files=taken).json()
        body = {"upload_id": _staged(site, "b.png", picture(9))}
        imported = site.api.post(f"/projects/{project}/imports", json=body).json()
        assert {one["reason"] for one in (*direct["reasons"], *imported["rejected"])} == {TAKEN}
        for answer in (direct, imported):
            assert "administrator can put it back into the storage" in answer["advice"]
            assert "deletes its labels" in answer["advice"]
    assert bucket.fetched == []
    bucket.down = False
    assert len(_labels(site, project, "b.png")) == 1
    fine = site.api.post(f"/projects/{project}/images", files=[("files", ("new.png", picture(1)))]).json()
    assert fine["added"] == 1 and fine["advice"] is None


def test_a_file_is_put_in_a_place_that_is_free_only(tmp_path):
    source, target = tmp_path / "s", tmp_path / "t"
    source.write_bytes(b"new")
    target.write_bytes(b"old")
    assert not placing.put_in_place(source, target)
    assert (source.read_bytes(), target.read_bytes()) == (b"new", b"old")
    target.unlink()
    assert placing.put_in_place(source, target)
    assert target.read_bytes() == b"new" and not source.exists()


def test_a_name_that_is_taken_again_at_once_keeps_its_new_file(site, project, bucket, monkeypatch):
    """Another server adds a picture of that name between the deletion of the row and that of the file."""
    repo = ProjectRepository.open(project_root(project))
    path = repo.images.path("b.png")
    delete = Images.delete

    def and_added_again(self: Images, ids: list[int]) -> dict[int, str]:
        gone = delete(self, ids)
        self.add([(path, 32, 24)])
        bucket.held[path] = picture(250)
        return gone

    monkeypatch.setattr(Images, "delete", and_added_again)
    answer = site.api.request("DELETE", f"/projects/{project}/images", json={"images": ["b.png"]})
    assert answer.json()["deleted"] == 1, answer.text
    assert bucket.held[path] == picture(250)


def test_a_bulk_deletion_removes_the_files_of_its_pictures_only(site, project, bucket):
    other = four_pictures(site, f"{project}Other")
    body = {"action": "delete", "images": ["a.png", "d.png"]}
    answer = site.api.post(f"/projects/{project}/images/bulk", json=body)
    assert answer.status_code < 300, answer.text
    assert site.job(answer.json()["id"])["result"] == {"deleted": 2}
    left = {(Path(path).parts[-3], Path(path).name) for path in bucket.held}
    assert {name for folder, name in left if folder == project} == {"b.png", "c.png"}
    assert {name for folder, name in left if folder == other} == {"a.png", "b.png", "c.png", "d.png"}
    assert set(_files(project)) <= bucket.held.keys()


def test_deleting_the_picture_of_a_frame_leaves_the_video(site, bucket, tmp_path):
    clip = film(tmp_path / "clip.mp4")
    name = f"Frames{time.monotonic_ns()}"
    site.sdk.create_project(name, setup_type="Video Detection", classes=["a"], files=[clip])
    repo = ProjectRepository.open(project_root(name))
    [video] = repo.videos.all()
    image_id = repo.videos.frame_image_id(video.video_id, 3)
    before = dict(bucket.held)
    deletion.delete_images(repo, [image_id])
    assert Path(video.path).is_file() and bucket.held == before


def _files(project: str) -> list[str]:
    return [str(path) for path in project_root(project).rglob("*.png")]
