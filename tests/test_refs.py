"""The commits, tags and branches of a project: their names, what each refuses, and what a comparison tells."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path

import pytest
from in_between import tried
from test_version_classes import _project

from visiofirm.core.versions import canonical
from visiofirm.db.refs import Refs
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound, ValidationFailed
from visiofirm.services.versions import (
    branches,
    committing,
    comparing,
    lineage,
    merging,
    policy,
    reading,
    refs,
)


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    made = _project(tmp_path, SetupType.BOUNDING_BOX, images=2)
    for image_id in _images(made):
        _save(made, image_id, [])
    return made


def _box(label: str, x: float = 4.0) -> Annotation:
    return Annotation(label=label, kind=AnnotationKind.RECT, box=BBox.from_sequence([x, 4, 10, 10]))


def _save(repo: ProjectRepository, image_id: int, items: list[Annotation]) -> None:
    repo.annotations.replace(image_id, items, user_id=None, mark_reviewed=False)


def _images(repo: ProjectRepository) -> list[int]:
    return [record.image_id for record in repo.images.all()]


def test_names(repo: ProjectRepository) -> None:
    committing.commit(repo, "One", allow_empty=True)
    for name in ("", "  ", "a b", "/a", ".a", "a..b", "a" * 121, "é"):
        with pytest.raises(ValidationFailed, match="Ref names use"):
            refs.create_tag(repo, name)
        with pytest.raises(ValidationFailed, match="Ref names use"):
            branches.create_branch(repo, name)
    assert refs.create_tag(repo, " v1.0/a_b-c ").name == "v1.0/a_b-c"
    branches.create_branch(repo, "v1.0/a_b-c")
    for taken in ("main", "v1.0/a_b-c"):
        with pytest.raises(Conflict, match="Branch already exists"):
            branches.create_branch(repo, taken)
    with pytest.raises(Conflict, match="Tag already exists"):
        refs.create_tag(repo, "v1.0/a_b-c")


def test_a_project_without_a_commit(repo: ProjectRepository) -> None:
    assert [(ref.name, ref.commit_sha) for ref in refs.list_refs(repo)] == [("main", None)]
    assert lineage.log(repo, refs.head(repo)) == []
    assert reading.uncommitted(repo) == 0
    with pytest.raises(ValidationFailed, match="Nothing to tag"):
        refs.create_tag(repo, "v1")
    branch = branches.create_branch(repo, "work")
    assert refs.head(repo) == branch.commit_sha
    assert refs.count_refs(repo) == {"commits": 1, "branches": 2, "tags": 0}


def test_a_commit_by_the_start_of_its_name(repo: ProjectRepository) -> None:
    made = committing.commit(repo, "One", allow_empty=True)
    assert repo.commits.get(made.sha[:8]) == made
    assert refs.resolve(repo, made.sha[:8]) == ("commit", made.sha)
    for index in range(17):  # two of them start with the same digit
        committing.commit(repo, f"More {index}", allow_empty=True)
    shas = [commit.sha for commit in lineage.log(repo, refs.head(repo))]
    first = next(sha[0] for sha in shas if sum(other[0] == sha[0] for other in shas) > 1)
    with pytest.raises(ValidationFailed, match="Ambiguous commit prefix"):
        repo.commits.get(first)
    with pytest.raises(NotFound, match="Commit not found"):
        repo.commits.get("nothing")


def test_what_is_protected_is_not_deleted(repo: ProjectRepository) -> None:
    committing.commit(repo, "One", allow_empty=True)
    branches.create_branch(repo, "work")
    refs.create_tag(repo, "v1", protected=True)
    assert refs.set_protected(repo, "work", "branch", True).protected
    assert refs.set_protected(repo, "main", "branch", True).protected
    for name, kind in (("work", "branch"), ("v1", "tag")):
        with pytest.raises(ValidationFailed, match=f"Protected {kind}s cannot be deleted"):
            refs.delete_ref(repo, name, kind)
        refs.delete_ref(repo, name, kind, force=True)
        with pytest.raises(NotFound, match="not found"):
            refs.delete_ref(repo, name, kind)
        with pytest.raises(NotFound, match="not found"):
            refs.set_protected(repo, name, kind, False)
    with pytest.raises(ValidationFailed, match="main cannot be deleted"):
        refs.delete_ref(repo, "main", "branch")


def test_a_branch_deleted_and_made_again_has_nothing_of_the_first(repo: ProjectRepository) -> None:
    [first, _second] = _images(repo)
    committing.commit(repo, "One", allow_empty=True)
    branches.create_branch(repo, "work")
    branches.write_branch(repo, "work", first, [_box("car")])
    assert reading.uncommitted(repo, "work") == 1
    refs.delete_ref(repo, "work", "branch")
    branches.create_branch(repo, "work")
    assert reading.annotations_at(repo, first, "work") == []


def test_what_is_saved_on_a_branch_with_a_confidence_is_kept(repo: ProjectRepository) -> None:
    [first, _second] = _images(repo)
    committing.commit(repo, "One", allow_empty=True)
    branches.create_branch(repo, "work")
    branches.write_branch(repo, "work", first, [_box("car"), replace(_box("bus"), confidence=0.7)])
    found = reading.annotations_at(repo, first, "work")
    assert {(a.label, a.confidence) for a in found} == {("car", None), ("bus", None)}, (
        "as a save on main does"
    )


def test_who_may_write_a_branch_or_move_a_tag(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(policy, "require_feature", lambda *_named: None)
    committing.commit(repo, "One", allow_empty=True)
    branches.create_branch(repo, "work")
    policy.require_commit(repo, "work", 1)
    refs.set_protected(repo, "work", "branch", True)
    with pytest.raises(AuthorizationFailed, match="only through merge requests"):
        policy.require_commit(repo, "work", 1)
    with pytest.raises(NotFound, match="Branch not found"):
        policy.require_branch_write(repo, "other")
    policy.create_tag(repo, "v1")
    policy.require_tag_change(repo, "v1")
    policy.create_tag(repo, "v2", protected=True)
    with pytest.raises(AuthorizationFailed, match="Protected tags"):
        policy.require_tag_change(repo, "v2")


def test_a_branch_that_is_not_there_or_is_main(repo: ProjectRepository) -> None:
    [first, _second] = _images(repo)
    with pytest.raises(NotFound, match="Branch not found"):
        committing.commit(repo, "x", branch="other")
    with pytest.raises(NotFound, match="Branch not found"):
        branches.write_branch(repo, "other", first, [])
    with pytest.raises(ValidationFailed, match="main is written"):
        branches.write_branch(repo, "main", first, [])
    with pytest.raises(ValidationFailed, match="strategy is fail, theirs or ours"):
        merging.merge(repo, "main", strategy="mine")


def test_a_comparison_tells_what_became_of_each_object(repo: ProjectRepository) -> None:
    [first, second] = _images(repo)
    _save(repo, first, [_box("car"), _box("bus", 30), _box("car", 45)])
    committing.commit(repo, "One")
    _save(repo, first, [_box("bus"), _box("bus", 32), _box("car", 15)])
    _save(repo, second, [_box("car")])
    told = comparing.diff(repo, refs.head(repo), None)
    assert told["summary"] == {"images_changed": 2, "added": 2, "removed": 1, "relabeled": 1, "moved": 1}
    assert told["relabels"] == {"car->bus": 1} and told["to"] == "main"
    [one, two] = told["images"]
    assert [item["bbox"][0] for item in one["added"]] == [15] and len(two["added"]) == 1
    assert one["relabeled"][0]["from"] == "car" and one["moved"][0]["after"]["bbox"][0] == 32
    assert comparing.diff(repo, "@empty", None)["summary"]["added"] == 4
    short = comparing.diff(repo, "@empty", None, detail_limit=1)
    assert len(short["images"]) == 1 and short["summary"]["images_changed"] == 2


def test_only_one_side_of_a_merge_changed_an_image_or_both_did(repo: ProjectRepository) -> None:
    [first, second] = _images(repo)
    _save(repo, first, [_box("car")])
    committing.commit(repo, "One")
    branches.create_branch(repo, "work")
    branches.write_branch(repo, "work", first, [_box("bus")])
    plan = merging.plan_merge(repo, "work")
    assert (list(plan.apply), plan.conflicts, plan.base) == (["im00.png"], [], refs.head(repo))
    _save(repo, first, [replace(_box("car"), rotation=10.0)])
    branches.write_branch(repo, "work", second, [_box("car")])
    with pytest.raises(Conflict, match="Merge conflicts") as refused:
        merging.merge(repo, "work")
    assert refused.value.context == {"images": ["im00.png"], "count": 1}
    kept = merging.merge(repo, "work", strategy="ours", message="Ours")
    assert kept["images_applied"] == 1 and kept["conflicts"] == ["im00.png"]
    assert kept["commit"]["message"] == "Ours" and kept["commit"]["merge_parent"]
    labels = [[a.label for a in repo.annotations.of_image(image)] for image in (first, second)]
    assert labels == [["car"], ["car"]]


@pytest.mark.parametrize("name", ["%", "_" * 40, "%a", ""])
def test_a_commit_is_not_found_by_a_pattern(repo: ProjectRepository, name: str) -> None:
    committing.commit(repo, "One", allow_empty=True)
    with pytest.raises(NotFound, match="Commit not found"):
        repo.commits.get(name)


@pytest.mark.parametrize("kind", ["tag", "branch"])
def test_a_ref_protected_meanwhile_is_not_deleted(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Whoever is second hears of it: a protected ref is there, or was gone when it was to be protected."""
    committing.commit(repo, "One", allow_empty=True)
    (refs.create_tag if kind == "tag" else branches.create_branch)(repo, "v1")
    told: list[object] = []
    protect = tried(lambda: refs.set_protected(repo, "v1", kind, True))
    delete = Refs.delete

    def after_the_check(self: Refs, *args: object) -> None:
        other = threading.Thread(target=lambda: told.append(protect()))
        other.start()
        other.join(timeout=1)  # it may have to wait
        others.append(other)
        delete(self, *args)

    others: list[threading.Thread] = []
    monkeypatch.setattr(Refs, "delete", after_the_check)
    refs.delete_ref(repo, "v1", kind)
    others[0].join(timeout=30)
    assert refs.get_ref(repo, "v1", kind) is None and isinstance(told[0], NotFound)


def test_a_commit_that_waited_for_another_is_the_newer(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    committing.commit(repo, "One", allow_empty=True)
    branches.create_branch(repo, "work")
    hold, waited = committing.hold_branches, []

    def after_another(*args: object) -> None:
        if not waited:
            waited.append(True)
            committing.commit(repo, "First", branch="work", allow_empty=True)
        hold(*args)

    monkeypatch.setattr(committing, "hold_branches", after_another)
    committing.commit(repo, "Second", branch="work", allow_empty=True)
    assert [made.message for made in lineage.log(repo, "work")] == ["Second", "First", "One"]


def test_objects_with_another_geometry_are_not_the_same_place() -> None:
    old = {"label": "car", "kind": "keypoints", "geometry": '{"at": 1}'}
    there, elsewhere = old | {"label": "bus"}, old | {"label": "bus", "geometry": '{"at": 2}'}
    assert comparing.changes_between([old], [there]).counts()["relabeled"] == 1
    assert comparing.changes_between([old], [elsewhere]).counts()["relabeled"] == 0


def test_a_merge_into_a_branch_is_what_the_branch_shows(repo: ProjectRepository) -> None:
    """What was saved on it before its commit is in the commit, and not over what comes after."""
    image_id = _images(repo)[0]
    _save(repo, image_id, [_box("car", 1)])
    committing.commit(repo, "First")
    branches.create_branch(repo, "ours")
    branches.write_branch(repo, "ours", image_id, [_box("car", 3)])
    committing.commit(repo, "Moved", branch="ours")
    assert reading.uncommitted(repo, "ours") == 0
    branches.create_branch(repo, "theirs", "ours")
    branches.write_branch(repo, "theirs", image_id, [_box("car", 5)])
    committing.commit(repo, "Moved on", branch="theirs")
    merging.merge(repo, "theirs", "ours")
    [shown] = reading.annotations_at(repo, image_id, "ours")
    assert shown.box is not None and shown.box.x == 5


def test_a_commit_tells_how_many_images_it_changed(repo: ProjectRepository) -> None:
    first, second = _images(repo)
    _save(repo, first, [_box("car")])
    assert "images_changed" not in committing.commit(repo, "First").stats
    _save(repo, first, [])
    _save(repo, second, [_box("car")])
    assert committing.commit(repo, "Second").stats["images_changed"] == 2
    assert committing.commit(repo, "Same", allow_empty=True).stats["images_changed"] == 0


@pytest.mark.parametrize(("x", "told"), [(9.0, "moved"), (10.0, "added")])
def test_an_object_has_moved_while_it_overlaps_what_it_was_by_0_3(x: float, told: str) -> None:
    """Of two boxes ten wide, 5 apart share a third and 6 apart a quarter."""
    changes = comparing.changes_between(canonical([_box("car")], 1), canonical([_box("car", x)], 1))
    assert changes.counts() == {"added": 0, "removed": 0, "relabeled": 0, "moved": 0} | (
        {"moved": 1} if told == "moved" else {"added": 1, "removed": 1}
    )
