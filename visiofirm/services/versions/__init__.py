"""Dataset versioning: commits, tags, branches, diffs and merges of annotations.

The model is git's, reduced to what a labelled dataset needs:

* A **blob** is one image's human annotations in canonical JSON, stored once
  per project under its SHA-256 (:data:`annotation_blob`). Images are
  immutable files, so only annotations are versioned.
* A **commit** is a manifest ``{image name: blob hash}`` plus a parent. An
  image whose annotations did not change costs nothing in a new commit.
* ``main`` has a working tree: the live ``annotation`` table every editor
  writes to. Committing snapshots it.
* Any other **branch** keeps its working state as an overlay
  (:data:`branch_entry`) of images that differ from the branch's head commit,
  so an agent or a team can work without touching ``main``.
* A **tag** names a commit forever; exporting from a tag is reproducible.

Merging is three-way per image against the merge base: an image changed only
on the branch takes the branch's version, one changed only on the target keeps
it, and one changed on both to different results is a conflict.

What holds for every version:

* An object names its task, in commits and on branches. Only a commit from
  before that has objects without one; :func:`~visiofirm.services.versions.reading.read` names them.
* A commit has the tasks and classes of its objects. One on ``main`` has the
  project's; one on a branch has those of the branch's head, and after them
  what its objects brought, so main's changes do not reach it.
* A version is read whole, and at one moment: :func:`~visiofirm.services.versions.reading.read` is the only way.
* A branch is written, committed and merged one at a time (:func:`~visiofirm.services.versions.refs.hold_branches`). A
  merge holds the images it may write as well, and only then reads main.
* An object whose task is gone stays in its version, and goes to no other task.
"""
