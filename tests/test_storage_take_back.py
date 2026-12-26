"""What a creation or an upload that fails had sent leaves the object storage again."""

from __future__ import annotations

import httpx
from media_site import Bucket, Site, picture
from storage_site import bucket, is_there, names_it_too, names_of, project, site

from visiofirm.accounts.access import project_root
from visiofirm.db.repository import ProjectRepository
from visiofirm.projects import VFProjects
from visiofirm.services.media import broken_off, journal

__all__ = ["bucket", "project", "site"]  # pytest finds its fixtures here


# ---------------------------------------------------------------- a creation that fails
def _created_with(site: Site, name: str) -> httpx.Response:
    upload = site.api.post("/uploads").json()["upload_id"]
    files = [("files", (f"{key}.png", picture(shade), "image/png")) for shade, key in enumerate("abcd")]
    assert site.api.post(f"/uploads/{upload}/batch", files=files).is_success
    body = {"name": name, "setup_type": "Bounding Box", "classes": ["a"], "upload_id": upload}
    return site.api.post("/projects", json=body)


def _not_the_third(bucket: Bucket, *, away: bool = False) -> None:
    def third(path: str) -> None:
        if path.endswith("c.png"):
            bucket.down = away
            raise ConnectionError("s3.internal refused")

    bucket.while_sending = third


def test_a_creation_that_fails_takes_back_what_it_sent(site, bucket):
    _not_the_third(bucket)
    assert _created_with(site, "Fails").status_code == 503
    assert not is_there("Fails") and bucket.held == {}


def test_what_cannot_be_taken_back_goes_at_the_next_start(site, bucket):
    _not_the_third(bucket, away=True)
    assert _created_with(site, "FailsAway").status_code == 503
    assert not is_there("FailsAway") and names_of(list(bucket.held)) == ["a.png", "b.png"]
    broken_off.settle()  # still away
    assert len(bucket.held) == 2
    bucket.down = False
    broken_off.settle()
    assert bucket.held == {}


def test_what_a_new_project_of_the_name_sent_stays_at_the_next_start(site, bucket):
    _not_the_third(bucket, away=True)
    assert _created_with(site, "FailsOnce").status_code == 503
    bucket.down, bucket.while_sending = False, lambda _: None
    body = {"name": "FailsOnce", "setup_type": "Bounding Box", "classes": ["a"]}
    assert site.api.post("/projects", json=body).status_code == 201
    files = [("files", ("a.png", picture(9), "image/png"))]
    assert site.api.post("/projects/FailsOnce/images", files=files).json()["added"] == 1
    assert names_of(list(bucket.held)) == ["a.png", "b.png"]
    broken_off.settle()
    assert names_of(list(bucket.held)) == ["a.png"], "b.png is nobody's"


def test_what_was_sent_stays_while_another_project_names_it(site, project, bucket):
    late = str(project_root(project) / "images" / "late.png")

    def deleted_and_named(_path: str) -> None:
        bucket.while_sending = lambda _: None
        assert VFProjects.delete_project(project) is True
        names_it_too(site, f"{project}too", late)

    bucket.while_sending = deleted_and_named
    files = [("files", ("late.png", picture(9), "image/png"))]
    assert site.api.post(f"/projects/{project}/images", files=files).status_code == 404
    assert late in bucket.held


# ---------------------------------------------------------------- an upload that fails
def _answer_lost(bucket: Bucket) -> None:
    """The next file arrives, and the storage does not say so."""
    real = bucket.upload

    def once(path: str) -> None:
        bucket.upload = real
        real(path)
        raise TimeoutError("no answer")

    bucket.upload = once


def _send_late(site: Site, project: str) -> httpx.Response:
    files = [("files", ("late.png", picture(9), "image/png"))]
    return site.api.post(f"/projects/{project}/images", files=files)


def test_a_failed_upload_keeps_its_name_until_its_file_has_left_the_storage(site, project, bucket):
    _answer_lost(bucket)
    real = bucket.delete_many
    again = []

    def sent_again_meanwhile(paths):
        bucket.delete_many = real
        again.append(_send_late(site, project))
        return real(paths)

    bucket.delete_many = sent_again_meanwhile
    assert _send_late(site, project).status_code == 503
    assert again[0].json()["added"] == 0, "the name is not free yet"
    assert names_of(list(bucket.held)) == ["a.png", "b.png", "c.png", "d.png"]
    assert _send_late(site, project).json()["added"] == 1
    assert "late.png" in names_of(list(bucket.held))


def test_a_name_sent_again_is_spared_by_the_next_start(site, project, bucket):
    _answer_lost(bucket)
    real = bucket.delete_many

    def away(_paths):
        raise ConnectionError("s3.internal refused")

    bucket.delete_many = away
    assert _send_late(site, project).status_code == 503
    assert len(site.api.get(f"/projects/{project}/images").json()) == 4, "its name is free again"
    bucket.delete_many = real
    assert _send_late(site, project).json()["added"] == 1
    broken_off.settle()
    assert len(bucket.held) == 5


def test_the_next_start_leaves_what_another_process_is_sending(site, project, bucket):
    late = str(project_root(project) / "images" / "late.png")
    bucket.held[late] = picture(9)
    repo = ProjectRepository.open(project_root(project))
    stopped, alive = journal.Journal(repo), journal.Journal(repo)
    stopped.note(journal.Line(sent=late))
    stopped.close(done=False)
    alive.note(journal.Line(target=late))
    broken_off.settle()
    assert late in bucket.held
    alive.close(done=True)
    broken_off.settle()
    assert late not in bucket.held
