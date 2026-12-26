"""What a deletion takes out of a plugin's object storage, and what it does when the storage fails."""

from __future__ import annotations

import logging
import shutil
import time
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread

import pytest
from fastapi import FastAPI
from media_site import Bucket, film, four_pictures, picture
from sqlalchemy import event, insert, select, text, update
from storage_site import bucket, is_there, names_it_too, names_of, project, site

import visiofirm
import visiofirm.storage
from visiofirm import events
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import get_user_by_username
from visiofirm.cli.projects import delete_project
from visiofirm.config import get_settings
from visiofirm.core import actor
from visiofirm.db.engine import connection, get_engine, transaction
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.removal_lock import held_for_removal
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image
from visiofirm.db.tables import project as projects
from visiofirm.errors import StorageUnavailable
from visiofirm.imageremover import VFImageRemover
from visiofirm.plugins import registry
from visiofirm.projects import VFProjects
from visiofirm.services.media import placing
from visiofirm.services.project_removal import Removal

__all__ = ["bucket", "project", "site"]  # pytest finds its fixtures here
ON_POSTGRESQL = get_settings().database_url.startswith("postgres")


# ---------------------------------------------------------------- a project
def test_the_files_of_a_deleted_project_leave_the_storage(site, project, bucket):
    bucket.held["another project's"] = b"x"
    root = project_root(project)
    assert site.api.delete(f"/projects/{project}").status_code == 204
    assert list(bucket.held) == ["another project's"]
    [asked] = [paths for paths in bucket.asked if paths]
    assert names_of(asked) == ["a.png", "b.png", "c.png", "d.png"], "in one call"
    assert not is_there(project) and not root.exists()


def test_a_video_goes_and_its_frames_are_no_files(site, bucket, tmp_path):
    name = "GoneFilm"
    clip = film(tmp_path / "clip.mp4")
    site.sdk.create_project(name, setup_type="Video Segmentation", classes=["a"], files=[clip])
    repo = ProjectRepository.open(project_root(name))
    repo.videos.frame_image_id(repo.videos.all()[0].video_id, 2)
    assert names_of(list(bucket.held)) == ["clip.mp4"]
    assert site.api.delete(f"/projects/{name}").status_code == 204
    assert bucket.held == {} and [names_of(paths) for paths in bucket.asked if paths] == [["clip.mp4"]]


@pytest.mark.parametrize("trouble", ["one stays", "away", "closed"])
def test_a_project_stays_while_the_storage_does_not_let_go(site, project, bucket, trouble, caplog):
    path = next(path for path in bucket.held if path.endswith("b.png"))
    if trouble == "one stays":
        bucket.keeps = {path: "AccessDenied"}
    bucket.down, bucket.closed = trouble == "away", trouble == "closed"
    refused = site.api.delete(f"/projects/{project}")
    assert refused.status_code == 503 and refused.json()["error"] == "storage_unavailable", refused.text
    assert ("delete it again" in refused.json()["detail"]) == (trouble != "closed")
    assert ("AccessDenied" in caplog.text) == (trouble == "one stays")
    assert is_there(project) and Path(path).is_file()
    record = get_organisation_store().project_record(project)
    assert record is not None and record.archived == (trouble != "closed")
    assert len(site.api.get(f"/projects/{project}/images").json()) == 4
    bucket.keeps, bucket.down, bucket.closed = {}, False, False
    assert site.api.delete(f"/projects/{project}").status_code == 204
    assert bucket.held == {} and not is_there(project)


def test_a_file_that_another_project_names_too_stays(site, project, bucket):
    other = four_pictures(site, f"{project}too")
    shared = next(path for path in bucket.held if project in Path(path).parts and path.endswith("a.png"))
    repo = ProjectRepository.open(project_root(other))
    with repo.project_scope.changing() as conn:
        conn.execute(insert(image).values(project_id=repo.project_id, path=shared, width=32, height=24))
    assert site.api.delete(f"/projects/{project}").status_code == 204
    assert shared in bucket.held and len(bucket.held) == 5


def test_a_picture_being_sent_when_the_deletion_looks_does_not_stay(site, project, bucket):
    """It is in no list yet when the objects go, and its record would go with the project's."""
    sending, looked = Event(), Event()

    def slowly(_path: str) -> None:
        sending.set()
        assert looked.wait(20)

    answers = []

    def upload() -> None:
        files = [("files", ("late.png", picture(9), "image/png"))]
        answers.append(site.api.post(f"/projects/{project}/images", files=files))

    bucket.while_sending = slowly
    other = Thread(target=upload)
    other.start()
    assert sending.wait(20)
    real = bucket.delete_many

    def then_it_arrives(paths):
        gone = real(paths)
        if paths and not looked.is_set():
            looked.set()
            other.join(20)
        return gone

    bucket.delete_many = then_it_arrives
    assert VFProjects.delete_project(project) is True
    assert bucket.held == {}
    assert answers[0].status_code in (404, 409), answers[0].text


def _hanging(bucket: Bucket) -> tuple[Event, Event]:
    """The first deletion of objects begins, and goes on when it is told."""
    begun, go = Event(), Event()
    real = bucket.delete_many

    def slowly(paths):
        if paths and not begun.is_set():
            begun.set()
            assert go.wait(20)
        return real(paths)

    bucket.delete_many = slowly
    return begun, go


def test_a_second_deletion_is_refused_and_the_first_spares_a_new_project_of_the_name(site, project, bucket):
    begun, go = _hanging(bucket)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(site.api.delete, f"/projects/{project}")
        assert begun.wait(20)
        began = time.monotonic()
        second = site.api.delete(f"/projects/{project}")
        assert second.status_code == 409 and "being deleted" in second.json()["detail"], second.text
        assert time.monotonic() - began < 5 and is_there(project)
        go.set()
        assert first.result(20).status_code == 204
    assert site.api.delete(f"/projects/{project}").status_code == 404
    four_pictures(site, project)
    assert len(bucket.held) == 4
    left = get_settings().tmp_dir / "deleting"
    assert not left.exists() or not list(left.iterdir())


def test_a_creation_that_fails_leaves_the_project_to_who_is_deleting_it(site, project, bucket):
    """Else its name was free, and the deletion went on to a new project's files."""
    begun, go = _hanging(bucket)
    repo = ProjectRepository.open(project_root(project))
    with ThreadPoolExecutor(1) as pool:
        deletion = pool.submit(site.api.delete, f"/projects/{project}")
        assert begun.wait(20)
        placing.remove_project(repo)
        assert is_there(project)
        go.set()
        assert deletion.result(20).status_code == 204
    assert not is_there(project)


@pytest.mark.skipif(not ON_POSTGRESQL, reason="SQLite has no connection that ends")
@pytest.mark.parametrize("ends", ["for being idle", "cut off"])
def test_a_deletion_outlives_what_ends_an_idle_connection(site, project, bucket, monkeypatch, ends):
    real = bucket.delete_many
    repo = ProjectRepository.open(project_root(project))

    def slowly(paths):
        if paths and ends == "cut off":
            with transaction() as conn:
                holding = "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory' AND database = "
                conn.execute(
                    text(f"{holding}(SELECT oid FROM pg_database WHERE datname = current_database())")
                )
        elif paths:
            time.sleep(1.5)
            with held_for_removal(repo.project_id) as free:
                assert not free, "it is still kept from others"
        return real(paths)

    bucket.delete_many = slowly

    @event.listens_for(get_engine(), "begin")
    def impatient(conn) -> None:
        conn.exec_driver_sql("SET LOCAL idle_in_transaction_session_timeout = '700ms'")

    try:
        assert site.api.delete(f"/projects/{project}").status_code == 204
    finally:
        event.remove(get_engine(), "begin", impatient)
    assert bucket.held == {} and not is_there(project) and not project_root(project).exists()


def _told(monkeypatch) -> list[tuple[str, int | None]]:
    told: list[tuple[str, int | None]] = []
    real = events.emit

    def noting(action, **details):
        told.append((action, actor.current().user_id))
        return real(action, **details)

    monkeypatch.setattr(events, "emit", noting)
    return told


def test_who_deletes_is_said_to_have_archived_what_stays(site, project, bucket, monkeypatch):
    me = get_user_by_username("storageremoval").id
    told = _told(monkeypatch)
    bucket.closed = True
    assert site.api.delete(f"/projects/{project}").status_code == 503
    assert told == [], "nothing was archived"
    bucket.closed, bucket.down = False, True
    assert site.api.delete(f"/projects/{project}").status_code == 503
    assert site.api.delete(f"/projects/{project}").status_code == 503
    assert told == [("project.archived", me)], "once"
    bucket.down = False
    assert site.api.delete(f"/projects/{project}").status_code == 204
    assert told[1:] == [("project.deleted", me)]


def test_an_earlier_archive_keeps_its_date(site, project, bucket):
    long_ago = datetime(2025, 3, 1, tzinfo=UTC)
    with transaction() as conn:
        conn.execute(update(projects).where(projects.c.folder == project).values(archived_at=long_ago))
        before = conn.execute(select(projects.c.archived_at).where(projects.c.folder == project)).scalar_one()
    bucket.down = True
    assert site.api.delete(f"/projects/{project}").status_code == 503
    with connection() as conn:
        after = conn.execute(select(projects.c.archived_at).where(projects.c.folder == project)).scalar_one()
    assert after == before


def test_others_write_while_the_storage_takes_its_time(site, project, bucket):
    begun, go = _hanging(bucket)
    with ThreadPoolExecutor(1) as pool:
        deletion = pool.submit(site.api.delete, f"/projects/{project}")
        assert begun.wait(20)
        began = time.monotonic()
        body = {"name": f"{project}else", "setup_type": "Bounding Box", "classes": ["a"]}
        assert site.api.post("/projects", json=body).status_code == 201
        assert time.monotonic() - began < 5
        late = [("files", ("late.png", picture(9), "image/png"))]
        assert site.api.post(f"/projects/{project}/images", files=late).json()["error"] == "archived"
        go.set()
        assert deletion.result(20).status_code == 204
    assert bucket.held == {}


def test_a_project_unarchived_meanwhile_stays(site, project, bucket):
    real = bucket.delete_many

    def then_unarchived(paths):
        if paths:
            get_organisation_store().set_archived(project, False)
        return real(paths)

    bucket.delete_many = then_unarchived
    refused = site.api.delete(f"/projects/{project}")
    assert refused.status_code == 409 and "unarchived" in refused.json()["detail"], refused.text
    bucket.delete_many = real
    assert site.api.delete(f"/projects/{project}").status_code == 204


def test_a_picture_on_its_way_when_its_project_is_deleted_does_not_stay(site, project, bucket):
    def deleted(path: str) -> None:
        bucket.while_sending = lambda _: None
        assert VFProjects.delete_project(project) is True

    bucket.while_sending = deleted
    files = [("files", ("late.png", picture(9), "image/png"))]
    assert site.api.post(f"/projects/{project}/images", files=files).status_code == 404
    assert bucket.held == {}


def test_of_a_linked_folder_no_file_goes_and_the_log_names_them(project, bucket, tmp_path, caplog):
    """The files are where the link leads: no storage would know them by the name that they were sent with."""
    root = project_root(project)
    there = tmp_path / "elsewhere"
    shutil.move(root, there)
    root.symlink_to(there, target_is_directory=True)
    assert VFProjects.delete_project(project) is True
    assert len(bucket.held) == 4 and all(path in caplog.text for path in bucket.held)
    assert not root.is_symlink() and (there / "images" / "a.png").is_file()


@pytest.mark.parametrize("linked", ["", "images"])
def test_the_files_of_a_project_that_a_link_leads_to_stay(site, project, bucket, caplog, linked):
    other = four_pictures(site, f"{project}led")
    theirs = [path for path in bucket.held if other in Path(path).parts]
    asked = project_root(project) / linked
    shutil.rmtree(asked)
    asked.symlink_to(project_root(other) / linked, target_is_directory=True)
    assert VFProjects.delete_project(project) is True
    assert not [path for paths in bucket.asked for path in paths]
    assert set(theirs) <= bucket.held.keys() and all(Path(path).is_file() for path in theirs)
    assert str(Path(project, "images", "a.png")) in caplog.text


def test_a_video_that_another_project_names_too_stays(site, bucket, tmp_path):
    name = "SharedFilm"
    clip = film(tmp_path / "clip.mp4")
    site.sdk.create_project(name, setup_type="Video Segmentation", classes=["a"], files=[clip])
    [shared] = bucket.held
    names_it_too(site, f"{name}too", shared, clip=True)
    assert site.api.delete(f"/projects/{name}").status_code == 204
    assert shared in bucket.held


def test_a_record_without_a_folder_of_its_own_takes_nothing(site, project, bucket):
    """On a disk that takes two names for one, the folder and all in it are the other project's."""
    empty = {"name": f"{project}twin", "setup_type": "Bounding Box", "classes": ["a"]}
    assert site.api.post("/projects", json=empty).status_code == 201
    twin = ProjectRepository.open(project_root(empty["name"]))
    Removal(twin, project_root(project), record_only=True).carry_out()
    assert not is_there(empty["name"]) and is_there(project)
    assert len(bucket.held) == 4 and not any(bucket.asked)


# ---------------------------------------------------------------- images
def test_images_leave_the_storage_in_one_call(site, project, bucket):
    names = ["a.png", "b.png", "c.png"]
    bucket.asked.clear()
    gone = site.api.request("DELETE", f"/projects/{project}/images", json={"images": names})
    assert gone.json()["deleted"] == 3
    assert [names_of(paths) for paths in bucket.asked if paths] == [names]
    assert names_of(list(bucket.held)) == ["d.png"]


def test_images_stay_where_the_storage_is_not_open(site, project, bucket):
    bucket.closed = True
    refused = site.api.request("DELETE", f"/projects/{project}/images", json={"images": ["a.png"]})
    assert refused.status_code == 503, refused.text
    assert len(site.api.get(f"/projects/{project}/images").json()) == 4 and len(bucket.held) == 4
    assert all(Path(path).is_file() for path in bucket.held)


def test_an_image_whose_file_stays_is_deleted_and_logged(site, project, bucket, caplog):
    path = next(path for path in bucket.held if path.endswith("a.png"))
    bucket.keeps = {path: "AccessDenied"}
    with caplog.at_level(logging.ERROR):
        gone = site.api.request("DELETE", f"/projects/{project}/images", json={"images": ["a.png", "b.png"]})
    assert gone.json()["deleted"] == 2 and path in bucket.held
    assert f"did not delete {path}: AccessDenied" in caplog.text


def test_a_deleted_image_that_another_project_names_too_keeps_its_file(site, project, bucket):
    shared = next(path for path in bucket.held if path.endswith("a.png"))
    names_it_too(site, f"{project}too", shared)
    gone = site.api.request("DELETE", f"/projects/{project}/images", json={"images": ["a.png", "b.png"]})
    assert gone.json()["deleted"] == 2
    assert shared in bucket.held and Path(shared).is_file()
    assert not [path for path in bucket.held if Path(path).parts[-3:] == (project, "images", "b.png")]


# ---------------------------------------------------------------- without a server
def _command(name: str) -> None:
    assert delete_project(Namespace(project=name, yes=True)) == 0


def _script(name: str) -> None:
    assert VFProjects.delete_project(name) is True


@pytest.mark.parametrize("delete", [_command, _script])
def test_a_command_and_a_script_open_the_storage_first(project, bucket, monkeypatch, delete):
    """No start hook ran for them: the files stayed in the storage, and nobody said so."""
    monkeypatch.setattr(registry, "storage", None)
    monkeypatch.setattr(registry, "open_storage", lambda: bucket)
    delete(project)
    assert bucket.held == {} and not is_there(project)


def test_a_command_says_that_the_storage_is_not_open(project, bucket, monkeypatch):
    bucket.closed = True
    monkeypatch.setattr(registry, "storage", None)
    monkeypatch.setattr(registry, "open_storage", lambda: bucket)
    with pytest.raises(StorageUnavailable):
        _command(project)
    assert is_there(project) and len(bucket.held) == 4


def test_a_script_loads_the_plugin_that_has_the_storage(bucket, monkeypatch):
    monkeypatch.setattr(registry, "storage", None)
    monkeypatch.setattr(registry, "open_storage", None)
    monkeypatch.setattr(
        visiofirm.storage, "load_plugins", lambda: setattr(registry, "open_storage", lambda: bucket)
    )
    assert visiofirm.storage.open_storage() is bucket


def test_so_does_a_script_that_removes_an_image(project, bucket, monkeypatch):
    monkeypatch.setattr(registry, "storage", None)
    monkeypatch.setattr(registry, "open_storage", lambda: bucket)
    assert VFImageRemover(ProjectRepository.open(project_root(project)), image_name="a.png").remove() is True
    assert names_of(list(bucket.held)) == ["b.png", "c.png", "d.png"]


def test_the_server_opens_it_before_the_start_hooks(bucket, monkeypatch):
    monkeypatch.setattr(visiofirm, "create_app", visiofirm.create_app)  # the import below hides the function
    from visiofirm.create_app import plugins_running

    seen: list[object] = []
    monkeypatch.setattr(registry, "storage", None)
    monkeypatch.setattr(registry, "open_storage", lambda: bucket)
    monkeypatch.setattr(registry, "startup", [lambda app: seen.append(registry.storage)])
    monkeypatch.setattr(registry, "shutdown", [])
    with plugins_running(FastAPI()):
        assert seen == [bucket]
